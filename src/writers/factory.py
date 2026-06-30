"""
Writer ファクトリモジュール。

出力フォーマット文字列から対応する BaseWriter インスタンスを生成する。
新しいフォーマットを追加する場合は以下の2手順のみでよい。

    1. writers/xxx_writer.py に BaseWriter を継承したクラスを実装する
    2. 本ファイルの _WRITER_REGISTRY に登録する

呼び出し側は具象クラス（TxtWriter 等）を一切知る必要がなく、
get_writer() のみに依存する。
"""

from __future__ import annotations

from config.settings import OutputFormat
from writers.base_writer import BaseWriter
from writers.txt_writer import TxtWriter

#: フォーマット名 → ライタークラスのレジストリ
#: 将来追加するライターはここに1行追加するだけでよい。
_WRITER_REGISTRY: dict[str, type[BaseWriter]] = {
    "txt": TxtWriter,
    # "srt": SrtWriter,
    # "vtt": VttWriter,
    # "json": JsonWriter,
}


def get_writer(output_format: OutputFormat) -> BaseWriter:
    """
    出力フォーマットに対応する Writer インスタンスを返す。

    Args:
        output_format: 出力フォーマット文字列。

    Returns:
        対応する BaseWriter インスタンス。

    Raises:
        ValueError: 未対応のフォーマットが指定された場合。
    """
    writer_class = _WRITER_REGISTRY.get(output_format)
    if writer_class is None:
        supported = ", ".join(_WRITER_REGISTRY.keys())
        raise ValueError(
            f"未対応の出力フォーマット: '{output_format}'。"
            f"対応フォーマット: {supported}"
        )
    return writer_class()