"""
文字起こしモジュール。
Faster-Whisper を使用して音声ファイルを日本語テキストに変換する。
モデルのロードはインスタンス生成時に一度だけ行い、複数ファイル処理で再利用する。

修正内容:
- VAD（Voice Activity Detection）を有効化し、無音・非音声区間に起因する
  幻覚的な繰り返しを抑制する。
- 連続して完全に同じテキストが出力された場合、2回目以降をスキップする。
  ただし、実際の発話で同じ文を繰り返している可能性もあるため、
  必要に応じて SUPPRESS_CONSECUTIVE_DUPLICATES を False にすること。
"""

from __future__ import annotations

from pathlib import Path
from typing import Callable

from config.settings import AppSettings
from writers import TranscriptionResult, TranscriptionSegment
from utils.logger import get_logger

logger = get_logger("core.transcriber")


#: VAD を有効にするかどうか
VAD_FILTER_ENABLED: bool = True

#: VAD パラメータ
#:
#: - min_silence_duration_ms:
#:     この長さ以上の無音を「無音区間」として扱う。
#:     値を大きくするほど保守的になり、会話を切りにくくなる。
#:
#: - speech_pad_ms:
#:     音声区間の前後に少し余裕を持たせる。
#:     語頭・語尾が切れるのを防ぐ効果がある。
VAD_PARAMETERS: dict[str, int] = {
    "min_silence_duration_ms": 500,
    "speech_pad_ms": 400,
}

#: 連続する完全重複テキストをスキップするかどうか
#:
#: True の場合、直前セグメントと完全に同じテキストが連続したとき、
#: 2回目以降を出力から除外する。
#: 実際の発言の繰り返しまで消したくない場合は False にする。
SUPPRESS_CONSECUTIVE_DUPLICATES: bool = True


class WhisperTranscriber:
    """
    Faster-Whisper を使用した文字起こしクラス。

    Attributes:
        _settings: アプリケーション設定。
        _model: ロード済み WhisperModel インスタンス（遅延初期化）。
        _device: 使用デバイス（"cuda" または "cpu"）。
        _compute_type: 量子化タイプ。
    """

    def __init__(self, settings: AppSettings) -> None:
        """
        WhisperTranscriber を初期化する。

        Args:
            settings: アプリケーション設定。
        """
        self._settings = settings
        self._model = None
        self._device: str = settings.resolve_device()
        self._compute_type: str = settings.resolve_compute_type(self._device)

        logger.info(
            "Transcriber 初期化: model=%s, device=%s, compute_type=%s",
            settings.model_size,
            self._device,
            self._compute_type,
        )

    @property
    def is_model_loaded(self) -> bool:
        """モデルが既にロード済みかどうか。"""
        return self._model is not None

    def load_model(
        self,
        progress_callback: Callable[[str], None] | None = None,
    ) -> None:
        """
        Whisper モデルをロードする。
        既にロード済みの場合は何もしない。

        Args:
            progress_callback: 進捗メッセージを受け取るコールバック関数。

        Raises:
            RuntimeError: モデルのロードに失敗した場合。
        """
        if self._model is not None:
            return

        try:
            from faster_whisper import WhisperModel  # type: ignore[import]
        except ImportError as exc:
            raise RuntimeError(
                "faster-whisper がインストールされていません。"
                "`pip install faster-whisper` を実行してください。"
            ) from exc

        logger.info(
            "model=%s, device=%s, compute_type=%s",
            self._settings.model_size,
            self._device,
            self._compute_type,
        )

        if progress_callback:
            progress_callback(
                f"モデルをロード中: {self._settings.model_size} ({self._device})"
            )

        try:
            self._model = WhisperModel(
                self._settings.model_size,
                device=self._device,
                compute_type=self._compute_type,
            )
        except Exception as exc:
            logger.exception("モデルのロードに失敗しました")
            raise RuntimeError(f"Whisper モデルのロードに失敗しました: {exc}") from exc

        logger.info("モデルロード完了")

        if progress_callback:
            progress_callback("モデルロード完了")

    def transcribe(
        self,
        audio_path: Path,
        progress_callback: Callable[[str], None] | None = None,
        segment_progress_callback: Callable[[float], None] | None = None,
    ) -> TranscriptionResult:
        """
        音声ファイルを文字起こしして結果を返す。

        Args:
            audio_path: 文字起こし対象の音声ファイルパス。
            progress_callback: 進捗メッセージを受け取るコールバック関数。
            segment_progress_callback:
                セグメント処理完了ごとに、そのセグメントの終了時刻（秒）を受け取るコールバック。
                文字起こしフェーズのリアルタイム進捗補正に使用する。
                None の場合は呼び出されない。

        Returns:
            文字起こし結果。

        Raises:
            RuntimeError: モデル未ロード、または文字起こし処理に失敗した場合。
            FileNotFoundError: 音声ファイルが存在しない場合。
        """
        if not audio_path.exists():
            raise FileNotFoundError(f"音声ファイルが見つかりません: {audio_path}")

        if self._model is None:
            raise RuntimeError(
                "モデルがロードされていません。load_model() を先に呼び出してください。"
            )

        logger.info("文字起こし開始: %s", audio_path.name)

        if progress_callback:
            progress_callback(f"文字起こし中: {audio_path.name}")

        try:
            # VAD を有効化して、無音・非音声区間をできるだけ除外する。
            #
            # これにより、無音や環境音に対して Whisper が勝手に文章を生成してしまう
            # いわゆる「幻覚」や、同じ文章の繰り返しをある程度抑制できる。
            segments_iter, info = self._model.transcribe(
                str(audio_path),
                language=self._settings.language,
                beam_size=self._settings.beam_size,
                vad_filter=VAD_FILTER_ENABLED,
                vad_parameters=VAD_PARAMETERS,
            )
        except TypeError as exc:
            # 古い faster-whisper などでは VAD 引数が使えない可能性がある。
            # その場合は従来通り VAD なしで実行する。
            logger.warning(
                "VAD オプションが利用できなかったため、VAD なしで再試行します: %s",
                exc,
            )
            segments_iter, info = self._model.transcribe(
                str(audio_path),
                language=self._settings.language,
                beam_size=self._settings.beam_size,
            )

        segments: list[TranscriptionSegment] = []
        previous_text: str | None = None

        try:
            for segment in segments_iter:
                # 比較用にテキストを正規化する。
                # ただし保存自体は元の segment.text を使い、既存挙動に近づける。
                stripped_text = segment.text.strip()
                normalized_text = " ".join(stripped_text.split())

                # 空セグメントは基本的に意味がないためスキップする。
                if not normalized_text:
                    logger.debug(
                        "[%.2fs → %.2fs] (空セグメントをスキップ)",
                        segment.start,
                        segment.end,
                    )

                    if segment_progress_callback:
                        segment_progress_callback(segment.end)

                    continue

                # 直前と完全に同じテキストが連続した場合、2回目以降をスキップする。
                #
                # これはログで確認できたような
                #   力の反対側は、
                #   力の反対側は、
                #   力の反対側は、
                # のようなループに対する簡易的な対策である。
                #
                # 実際に話者が同じ文を繰り返している場合も消える可能性があるため、
                # 問題がある場合は SUPPRESS_CONSECUTIVE_DUPLICATES = False にする。
                if (
                    SUPPRESS_CONSECUTIVE_DUPLICATES
                    and normalized_text == previous_text
                ):
                    logger.debug(
                        "連続重複セグメントをスキップ: [%.2fs → %.2fs] %s",
                        segment.start,
                        segment.end,
                        normalized_text,
                    )
                else:
                    seg = TranscriptionSegment(
                        start=segment.start,
                        end=segment.end,
                        text=segment.text,
                    )
                    segments.append(seg)
                    previous_text = normalized_text

                    logger.debug(
                        "[%.2fs → %.2fs] %s",
                        segment.start,
                        segment.end,
                        stripped_text,
                    )

                # 重複スキップした場合でも進捗は進める。
                # そうしないと、ループ区間で進捗バーが止まって見える可能性がある。
                if segment_progress_callback:
                    segment_progress_callback(segment.end)

        except MemoryError as exc:
            logger.exception("メモリ不足により文字起こしに失敗しました")
            raise MemoryError(
                "メモリ不足です。より小さいモデルを使用するか、"
                "他のアプリケーションを終了してください。"
            ) from exc

        except Exception as exc:
            logger.exception("文字起こし中に予期しないエラーが発生しました")
            raise RuntimeError(f"文字起こしに失敗しました: {exc}") from exc

        result = TranscriptionResult(
            source_path=audio_path,
            language=info.language,
            segments=segments,
        )

        logger.info(
            "文字起こし完了: %s (言語=%s, セグメント数=%d)",
            audio_path.name,
            info.language,
            len(segments),
        )

        if progress_callback:
            progress_callback("文字起こし完了")

        return result

    def unload_model(self) -> None:
        """
        モデルをメモリから解放する。
        長時間アイドル状態が続く場合や終了時に呼び出す。
        """
        if self._model is not None:
            del self._model
            self._model = None
            logger.info("Whisper モデルをメモリから解放しました")