"""
writers パッケージ。

文字起こし結果を様々な形式で出力するための公開 API を提供する。
具象 Writer クラス（TxtWriter 等）を意識する必要はなく、
get_writer() でフォーマット文字列から取得するだけでよい。

    from writers import get_writer, TranscriptionResult, TranscriptionSegment

    writer = get_writer("txt")
    writer.write(result, output_path)

新しい出力フォーマットを追加する手順:
    1. writers/xxx_writer.py に BaseWriter を継承したクラスを実装する
    2. writers/factory.py の _WRITER_REGISTRY に登録する
    3. config/settings.py の OutputFormat 型に追加する
（呼び出し側のコードは変更不要）
"""

from __future__ import annotations

from writers.base_writer import BaseWriter, TranscriptionResult, TranscriptionSegment
from writers.factory import get_writer

__all__ = [
    "get_writer",
    "BaseWriter",
    "TranscriptionResult",
    "TranscriptionSegment",
]