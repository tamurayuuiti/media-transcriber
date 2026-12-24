"""
処理パイプラインモジュール。

UI から完全に独立した処理フローを管理する。
GUI はコールバックを渡すだけで、処理の詳細を知る必要がない。

将来的な拡張（CLI, Web API）でもこのモジュールをそのまま再利用できる。
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING, Callable

from config.settings import AppSettings
from core.audio_extractor import extract_audio_to_temp, get_audio_duration_seconds
from core.progress_estimator import (
    FileProgressEstimator,
    load_phase_time_model,
    save_phase_time_model,
)
from core.slide_media_extractor import (
    SlideMedia,
    extract_slide_media_to_temp,
    format_unavailable_slides,
)
from core.transcriber import WhisperTranscriber
from writers import get_writer
from utils.file_utils import (
    ensure_directory,
    is_audio_file,
    is_slide_file,
    is_supported_file,
    is_video_file,
    resolve_safe_output_path,
    validate_file_exists,
)
from utils.logger import get_logger

if TYPE_CHECKING:
    from writers import TranscriptionResult

logger = get_logger("core.pipeline")


@dataclass
class FileProcessingResult:
    """
    単一ファイルの処理結果を表すデータクラス。

    Attributes:
        source_path: 処理元ファイルパス。
        output_path: 出力先ファイルパス（成功時）。
        success: 処理が成功したかどうか。
        error_message: エラーメッセージ（失敗時）。
        warning_message: 成功したが、利用者に伝えるべき注意がある場合のメッセージ。
        elapsed_seconds: 処理にかかった秒数。
    """

    source_path: Path
    output_path: Path | None = None
    success: bool = False
    error_message: str = ""
    warning_message: str = ""
    elapsed_seconds: float = 0.0


@dataclass
class PipelineCallbacks:
    """
    パイプラインから UI へ通知するコールバック群。

    Attributes:
        on_status: ステータスメッセージ変更時に呼ばれる。
        on_file_start: ファイル処理開始時に呼ばれる。
        on_file_complete: ファイル処理完了時に呼ばれる。
        on_file_error: ファイル処理エラー時に呼ばれる。
        on_all_complete: 全ファイル処理完了時に呼ばれる。
        on_progress: 進捗率 (0.0〜1.0) 更新時に呼ばれる。
            1ファイル処理を主軸とした設計のため、この値は
            「現在処理中の1ファイル内でのフェーズベース進捗率」を表す
            （複数ファイル処理時もファイル間の平均ではなく、現在ファイルの
            進捗のみを反映する）。
        on_phase_change: 処理フェーズが切り替わった際に呼ばれる。
            フェーズ名（"model_load" / "audio_extract" / "transcribe" / "write"）を渡す。
        on_eta_update: 推定残り時間（秒）が更新された際に呼ばれる。
            推定不能な場合は None が渡される。
    """

    on_status: Callable[[str], None] = field(default=lambda msg: None)
    on_file_start: Callable[[Path, int, int], None] = field(
        default=lambda path, idx, total: None
    )
    on_file_complete: Callable[[FileProcessingResult], None] = field(
        default=lambda result: None
    )
    on_file_error: Callable[[FileProcessingResult], None] = field(
        default=lambda result: None
    )
    on_all_complete: Callable[[list[FileProcessingResult]], None] = field(
        default=lambda results: None
    )
    on_progress: Callable[[float], None] = field(default=lambda ratio: None)
    on_phase_change: Callable[[str], None] = field(default=lambda phase: None)
    on_eta_update: Callable[[float | None], None] = field(
        default=lambda seconds: None
    )


class TranscriptionPipeline:
    """
    文字起こし処理のパイプラインクラス。

    ファイルリストを受け取り、順番に処理する。
    GUI 非依存なため、CLI / Web API からも直接利用できる。

    Attributes:
        _settings: アプリケーション設定。
        _transcriber: 文字起こしインスタンス。
        _callbacks: UI 通知コールバック群。
        _is_cancelled: キャンセルフラグ。
    """

    def __init__(
        self,
        settings: AppSettings,
        callbacks: PipelineCallbacks | None = None,
    ) -> None:
        """
        TranscriptionPipeline を初期化する。

        Args:
            settings: アプリケーション設定。
            callbacks: UI 通知コールバック群。None の場合は何もしない。
        """
        self._settings = settings
        self._transcriber = WhisperTranscriber(settings)
        self._callbacks = callbacks or PipelineCallbacks()
        self._is_cancelled: bool = False
        # フェーズ時間モデルは出力ディレクトリに永続化し、実行間で学習を引き継ぐ。
        # 読み込みに失敗しても初期値が返るため、ここで例外は発生しない。
        self._phase_model = load_phase_time_model(settings.output_dir)

    def run(self, file_paths: list[Path]) -> list[FileProcessingResult]:
        """
        ファイルリストを順番に処理する。

        1ファイル処理を主軸とした設計のため、進捗・残り時間は常に
        「現在処理中のファイル」に対して計算される。複数ファイルの場合は
        ファイルごとにフェーズ進捗がリセットされ、次ファイルの推定に
        ファイル間の平均値は使用しない（各ファイルの音声長に基づく
        独立した推定を行う）。

        Args:
            file_paths: 処理対象のファイルパスリスト。

        Returns:
            各ファイルの処理結果リスト。
        """
        self._is_cancelled = False
        results: list[FileProcessingResult] = []

        valid_paths = self._validate_file_list(file_paths)
        if not valid_paths:
            self._callbacks.on_status("処理対象ファイルがありません")
            return results

        ensure_directory(self._settings.output_dir)

        total = len(valid_paths)
        model_already_loaded = False
        model_load_failed = False

        for index, file_path in enumerate(valid_paths):
            if self._is_cancelled:
                logger.info("処理がキャンセルされました")
                break

            if model_load_failed:
                # 直前のファイルでモデルロードに失敗した場合、
                # 無駄なリトライを避けるため残り全ファイルを即座にエラー扱いにする。
                results.append(
                    FileProcessingResult(
                        source_path=file_path,
                        success=False,
                        error_message="モデルロードに失敗したためスキップしました",
                    )
                )
                continue

            self._callbacks.on_file_start(file_path, index + 1, total)
            result = self._process_single_file(
                file_path, index, total, model_already_loaded
            )
            results.append(result)
            model_already_loaded = self._transcriber.is_model_loaded
            if not result.success and not model_already_loaded:
                model_load_failed = True

            if result.success:
                self._callbacks.on_file_complete(result)
            else:
                self._callbacks.on_file_error(result)

        # 実測値で更新されたフェーズ時間モデルを永続化し、次回起動時の推定精度を高める。
        save_phase_time_model(self._settings.output_dir, self._phase_model)

        self._callbacks.on_all_complete(results)
        return results

    def cancel(self) -> None:
        """処理のキャンセルを要求する。現在のファイルの処理完了後に停止する。"""
        self._is_cancelled = True
        logger.info("キャンセルが要求されました")

    def _process_single_file(
        self,
        file_path: Path,
        index: int,
        total: int,
        model_already_loaded: bool,
    ) -> FileProcessingResult:
        """
        単一ファイルの処理を実行する。

        Args:
            file_path: 処理対象のファイルパス。
            index: 現在のファイルインデックス（0始まり）。
            total: 全ファイル数。
            model_already_loaded: 既に Whisper モデルがロード済みかどうか。
                True の場合 model_load フェーズは瞬時に終わる扱いとする
                （2ファイル目以降は再ロードが発生しないため）。

        Returns:
            処理結果。
        """
        start_time = time.monotonic()
        logger.info("処理開始 (%d/%d): %s", index + 1, total, file_path.name)

        estimator = FileProgressEstimator(
            phase_model=self._phase_model,
            is_video=is_video_file(file_path),
        )

        try:
            result = self._execute_transcription(
                file_path, estimator, model_already_loaded
            )
            elapsed = time.monotonic() - start_time
            result.elapsed_seconds = elapsed

            logger.info(
                "処理完了 (%d/%d): %s → %s (%.1f秒)",
                index + 1,
                total,
                file_path.name,
                result.output_path,
                elapsed,
            )
            return result

        except Exception as exc:
            elapsed = time.monotonic() - start_time
            error_message = str(exc)
            logger.exception("処理エラー (%d/%d): %s", index + 1, total, file_path.name)
            return FileProcessingResult(
                source_path=file_path,
                success=False,
                error_message=error_message,
                elapsed_seconds=elapsed,
            )

    def _execute_transcription(
        self,
        file_path: Path,
        estimator: FileProgressEstimator,
        model_already_loaded: bool,
    ) -> FileProcessingResult:
        """
        ファイルの種別を判定して文字起こしを実行する内部メソッド。

        動画ファイルは音声抽出してから処理する。
        スライドは埋め込まれた音声・動画を取り出し、スライド順に処理する。
        4フェーズ（モデルロード・音声抽出・文字起こし・書き出し）それぞれで
        実測時間を計測し、estimator を通じて進捗・残り時間を UI に通知しつつ、
        フェーズ時間モデルを EMA 更新する（要件②③④⑤⑥）。

        Args:
            file_path: 処理対象のファイルパス。
            estimator: このファイル専用の進捗推定器。
            model_already_loaded: 既にモデルがロード済みかどうか。

        Returns:
            成功した処理結果。

        Raises:
            各種例外（呼び出し元でキャッチする）。
        """
        validate_file_exists(file_path)
        writer = get_writer(self._settings.output_format)
        warning_message = ""

        def status_update(msg: str) -> None:
            self._callbacks.on_status(msg)

        def notify_phase_progress(phase: str, local_ratio: float) -> None:
            """指定フェーズのローカル進捗から、全体進捗と残り時間を通知する。"""
            self._callbacks.on_progress(estimator.phase_progress(phase, local_ratio))
            self._callbacks.on_eta_update(
                estimator.estimate_remaining_seconds(phase, local_ratio)
            )

        # --- フェーズ1: モデルロード（0-10%） ---
        self._callbacks.on_phase_change("model_load")
        notify_phase_progress("model_load", 0.0)
        status_update("モデルを準備中...")
        phase_start = time.monotonic()
        try:
            self._transcriber.load_model(progress_callback=status_update)
        except RuntimeError as exc:
            logger.error("モデルロードエラー: %s", exc)
            raise
        if not model_already_loaded:
            estimator.record_observation(
                "model_load", time.monotonic() - phase_start
            )
        notify_phase_progress("model_load", 1.0)

        # --- フェーズ2: 音声抽出（10-30%, 動画・スライドのみ） ---
        if is_audio_file(file_path):
            audio_duration = get_audio_duration_seconds(file_path)
            estimator.set_audio_duration(audio_duration)
            transcription = self._run_transcribe_phase(
                file_path, estimator, status_update, notify_phase_progress
            )
        elif is_video_file(file_path):
            self._callbacks.on_phase_change("audio_extract")
            notify_phase_progress("audio_extract", 0.0)
            status_update(f"音声抽出中: {file_path.name}")
            phase_start = time.monotonic()
            with extract_audio_to_temp(file_path) as audio_path:
                estimator.record_observation(
                    "audio_extract", time.monotonic() - phase_start
                )
                notify_phase_progress("audio_extract", 1.0)

                audio_duration = get_audio_duration_seconds(audio_path)
                estimator.set_audio_duration(audio_duration)

                transcription_raw = self._run_transcribe_phase(
                    audio_path, estimator, status_update, notify_phase_progress
                )
                # source_path を元の動画ファイルパスで上書き
                from writers import TranscriptionResult
                transcription = TranscriptionResult(
                    source_path=file_path,
                    language=transcription_raw.language,
                    segments=transcription_raw.segments,
                )
        elif is_slide_file(file_path):
            self._callbacks.on_phase_change("audio_extract")
            notify_phase_progress("audio_extract", 0.0)
            status_update(f"スライドの音声を取り出し中: {file_path.name}")
            # 動画の音声抽出とは所要時間の性質が異なるため、実測値は学習に使わない
            with extract_slide_media_to_temp(file_path) as extraction:
                notify_phase_progress("audio_extract", 1.0)
                if extraction.unavailable_slides:
                    warning_message = format_unavailable_slides(
                        extraction.unavailable_slides
                    )
                estimator.set_audio_duration(
                    sum(media.duration_seconds for media in extraction.media)
                )
                transcription = self._run_slide_transcribe_phase(
                    file_path,
                    extraction.media,
                    estimator,
                    status_update,
                    notify_phase_progress,
                )
        else:
            raise ValueError(f"非対応のファイル形式: {file_path.suffix}")

        # --- フェーズ4: 書き出し（95-100%） ---
        self._callbacks.on_phase_change("write")
        notify_phase_progress("write", 0.0)
        output_path = resolve_safe_output_path(
            self._settings.output_dir,
            file_path.stem,
            writer.file_extension,
        )
        status_update(f"保存中: {output_path.name}")
        phase_start = time.monotonic()
        writer.write(transcription, output_path)
        estimator.record_observation("write", time.monotonic() - phase_start)
        notify_phase_progress("write", 1.0)
        logger.info("保存完了: %s", output_path)

        return FileProcessingResult(
            source_path=file_path,
            output_path=output_path,
            success=True,
            warning_message=warning_message,
        )

    def _run_transcribe_phase(
        self,
        audio_path: Path,
        estimator: FileProgressEstimator,
        status_update: Callable[[str], None],
        notify_phase_progress: Callable[[str, float], None],
    ) -> TranscriptionResult:
        """
        文字起こしフェーズ（30-95%）を実行する内部ヘルパー。

        セグメント単位の実測進捗（要件⑤）でリアルタイムに進捗・残り時間を
        更新しつつ、フェーズ完了後に実測時間で EMA 更新する（要件⑥）。

        Args:
            audio_path: 文字起こし対象の音声ファイルパス（既に抽出済み）。
            estimator: このファイル専用の進捗推定器。
            status_update: ステータスメッセージ通知用コールバック。
            notify_phase_progress: フェーズ進捗通知用コールバック。

        Returns:
            文字起こし結果（writers.TranscriptionResult）。
        """
        self._callbacks.on_phase_change("transcribe")
        notify_phase_progress("transcribe", 0.0)
        phase_start = time.monotonic()

        transcription = self._transcriber.transcribe(
            audio_path,
            progress_callback=status_update,
            segment_progress_callback=lambda seconds: (
                self._notify_transcribe_progress(estimator, seconds)
            ),
        )

        estimator.record_observation("transcribe", time.monotonic() - phase_start)
        notify_phase_progress("transcribe", 1.0)
        return transcription

    def _run_slide_transcribe_phase(
        self,
        slide_path: Path,
        media: tuple[SlideMedia, ...],
        estimator: FileProgressEstimator,
        status_update: Callable[[str], None],
        notify_phase_progress: Callable[[str, float], None],
    ) -> TranscriptionResult:
        """
        スライドから取り出したメディアを順に文字起こしし、1つの結果にまとめる。

        セグメントの時刻は、全メディアを続けて再生したときの通算時刻にする。

        Args:
            slide_path: 元のスライドファイルパス。
            media: スライド順に並んだメディア（1件以上）。
            estimator: このファイル専用の進捗推定器（音声長は全メディアの合計）。
            status_update: ステータスメッセージ通知用コールバック。
            notify_phase_progress: フェーズ進捗通知用コールバック。

        Returns:
            スライド番号付きの文字起こし結果。
        """
        from writers import TranscriptionResult

        self._callbacks.on_phase_change("transcribe")
        notify_phase_progress("transcribe", 0.0)
        phase_start = time.monotonic()

        segments = []
        offset = 0.0
        for index, item in enumerate(media, start=1):
            status_update(
                f"文字起こし中: スライド {item.slide_number} ({index}/{len(media)})"
            )
            part = self._transcriber.transcribe(
                item.path,
                segment_progress_callback=lambda seconds, base=offset: (
                    self._notify_transcribe_progress(estimator, base + seconds)
                ),
            )
            segments.extend(
                replace(
                    segment,
                    start=segment.start + offset,
                    end=segment.end + offset,
                    slide_number=item.slide_number,
                )
                for segment in part.segments
            )
            offset += item.duration_seconds
            self._notify_transcribe_progress(estimator, offset)

        estimator.record_observation("transcribe", time.monotonic() - phase_start)
        notify_phase_progress("transcribe", 1.0)
        return TranscriptionResult(
            source_path=slide_path,
            language=self._settings.language,
            segments=segments,
        )

    def _notify_transcribe_progress(
        self, estimator: FileProgressEstimator, processed_audio_seconds: float
    ) -> None:
        """処理済みの音声長から、文字起こしフェーズの進捗と残り時間を通知する。"""
        audio_duration = estimator.audio_duration_seconds
        if audio_duration:
            local_ratio = min(1.0, processed_audio_seconds / audio_duration)
        else:
            local_ratio = 0.0
        self._callbacks.on_progress(estimator.phase_progress("transcribe", local_ratio))
        self._callbacks.on_eta_update(
            estimator.estimate_transcribe_remaining_seconds(processed_audio_seconds)
        )

    def _validate_file_list(self, file_paths: list[Path]) -> list[Path]:
        """
        ファイルリストを検証し、処理可能なファイルのみを返す。

        非対応形式や存在しないファイルはログに記録してスキップする。

        Args:
            file_paths: 入力ファイルパスリスト。

        Returns:
            処理可能なファイルパスリスト。
        """
        valid: list[Path] = []
        for path in file_paths:
            if not path.exists():
                logger.warning("ファイルが見つかりません（スキップ）: %s", path)
                continue
            if not is_supported_file(path):
                logger.warning("非対応形式（スキップ）: %s", path.suffix)
                continue
            valid.append(path)
        return valid