"""
処理パイプラインモジュール。

UI から完全に独立した処理フローを管理する。
GUI はコールバックを渡すだけで、処理の詳細を知る必要がない。

将来的な拡張（CLI, Web API）でもこのモジュールをそのまま再利用できる。
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from config.settings import AppSettings
from core.audio_extractor import extract_audio_to_temp
from core.transcriber import WhisperTranscriber
from writers import get_writer
from utils.file_utils import (
    ensure_directory,
    is_audio_file,
    is_supported_file,
    is_video_file,
    resolve_safe_output_path,
    validate_file_exists,
)
from utils.logger import get_logger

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
        elapsed_seconds: 処理にかかった秒数。
    """

    source_path: Path
    output_path: Path | None = None
    success: bool = False
    error_message: str = ""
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

    def run(self, file_paths: list[Path]) -> list[FileProcessingResult]:
        """
        ファイルリストを順番に処理する。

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

        self._callbacks.on_status("モデルを準備中...")
        try:
            self._transcriber.load_model(
                progress_callback=self._callbacks.on_status
            )
        except RuntimeError as exc:
            logger.error("モデルロードエラー: %s", exc)
            self._callbacks.on_status(f"エラー: {exc}")
            # 全ファイルをエラー扱いにして返す
            for path in valid_paths:
                results.append(
                    FileProcessingResult(
                        source_path=path,
                        success=False,
                        error_message=str(exc),
                    )
                )
            self._callbacks.on_all_complete(results)
            return results

        total = len(valid_paths)
        for index, file_path in enumerate(valid_paths):
            if self._is_cancelled:
                logger.info("処理がキャンセルされました")
                break

            self._callbacks.on_file_start(file_path, index + 1, total)
            result = self._process_single_file(file_path, index, total)
            results.append(result)

            if result.success:
                self._callbacks.on_file_complete(result)
            else:
                self._callbacks.on_file_error(result)

        self._callbacks.on_all_complete(results)
        return results

    def cancel(self) -> None:
        """処理のキャンセルを要求する。現在のファイルの処理完了後に停止する。"""
        self._is_cancelled = True
        logger.info("キャンセルが要求されました")

    def _process_single_file(
        self, file_path: Path, index: int, total: int
    ) -> FileProcessingResult:
        """
        単一ファイルの処理を実行する。

        Args:
            file_path: 処理対象のファイルパス。
            index: 現在のファイルインデックス（0始まり）。
            total: 全ファイル数。

        Returns:
            処理結果。
        """
        start_time = time.monotonic()
        logger.info("処理開始 (%d/%d): %s", index + 1, total, file_path.name)

        try:
            result = self._execute_transcription(file_path)
            elapsed = time.monotonic() - start_time
            result.elapsed_seconds = elapsed

            progress = (index + 1) / total
            self._callbacks.on_progress(progress)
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

    def _execute_transcription(self, file_path: Path) -> FileProcessingResult:
        """
        ファイルの種別を判定して文字起こしを実行する内部メソッド。

        動画ファイルは音声抽出してから処理する。

        Args:
            file_path: 処理対象のファイルパス。

        Returns:
            成功した処理結果。

        Raises:
            各種例外（呼び出し元でキャッチする）。
        """
        validate_file_exists(file_path)

        writer = get_writer(self._settings.output_format)

        def status_update(msg: str) -> None:
            self._callbacks.on_status(msg)

        if is_audio_file(file_path):
            transcription = self._transcriber.transcribe(
                file_path, progress_callback=status_update
            )
        elif is_video_file(file_path):
            status_update(f"音声抽出中: {file_path.name}")
            with extract_audio_to_temp(file_path) as audio_path:
                transcription = self._transcriber.transcribe(
                    audio_path, progress_callback=status_update
                )
                # source_path を元の動画ファイルパスで上書き
                from writers.base_writer import TranscriptionResult
                transcription = TranscriptionResult(
                    source_path=file_path,
                    language=transcription.language,
                    segments=transcription.segments,
                )
        else:
            raise ValueError(f"非対応のファイル形式: {file_path.suffix}")

        output_path = resolve_safe_output_path(
            self._settings.output_dir,
            file_path.stem,
            writer.file_extension,
        )

        status_update(f"保存中: {output_path.name}")
        writer.write(transcription, output_path)
        logger.info("保存完了: %s", output_path)

        return FileProcessingResult(
            source_path=file_path,
            output_path=output_path,
            success=True,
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