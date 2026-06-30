"""
文字起こしモジュール。

Faster-Whisper を使用して音声ファイルを日本語テキストに変換する。
モデルのロードはインスタンス生成時に一度だけ行い、複数ファイル処理で再利用する。
"""

from __future__ import annotations

from pathlib import Path
from typing import Callable

from config.settings import AppSettings
from writers import TranscriptionResult, TranscriptionSegment
from utils.logger import get_logger

logger = get_logger("core.transcriber")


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
            segment_progress_callback: セグメント処理完了ごとに、
                そのセグメントの終了時刻（秒）を受け取るコールバック。
                文字起こしフェーズのリアルタイム進捗補正に使用する（要件⑤）。
                None の場合は呼び出されない（既存呼び出し元との後方互換）。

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
            segments_iter, info = self._model.transcribe(
                str(audio_path),
                language=self._settings.language,
                beam_size=self._settings.beam_size,
            )

            segments: list[TranscriptionSegment] = []
            for segment in segments_iter:
                seg = TranscriptionSegment(
                    start=segment.start,
                    end=segment.end,
                    text=segment.text,
                )
                segments.append(seg)
                logger.debug(
                    "[%.2fs → %.2fs] %s",
                    segment.start,
                    segment.end,
                    segment.text.strip(),
                )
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