"""
core パッケージ。

UI 非依存の処理ロジック（音声抽出・文字起こし・パイプライン）を提供する。
GUI / CLI / Web API のいずれからも、本パッケージはこの公開 API のみに依存すればよい。

    from core import TranscriptionPipeline, PipelineCallbacks, FileProcessingResult

内部モジュール（audio_extractor, transcriber）への直接依存は避けること。
将来的な内部実装の変更（例: pipeline.py の分割）がこの公開 API に
影響しない限り、利用側のコードは変更不要となる。
"""

from __future__ import annotations

from core.pipeline import (
    FileProcessingResult,
    PipelineCallbacks,
    TranscriptionPipeline,
)

__all__ = [
    "TranscriptionPipeline",
    "PipelineCallbacks",
    "FileProcessingResult",
]