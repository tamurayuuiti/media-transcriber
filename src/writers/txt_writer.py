"""
TXT 形式出力ライターモジュール。

文字起こし結果をプレーンテキストで保存する。
"""

from __future__ import annotations

from pathlib import Path

from writers.base_writer import BaseWriter, TranscriptionResult

#: TXT ファイルエンコーディング
TXT_ENCODING: str = "utf-8"

#: ヘッダセパレータ
HEADER_SEPARATOR: str = "=" * 60


class TxtWriter(BaseWriter):
    """
    文字起こし結果を UTF-8 TXT 形式で保存するライター。

    出力例:
        ============================================================
        ファイル: example.mp4
        言語: ja
        ============================================================

        [テキスト本文]
    """

    @property
    def file_extension(self) -> str:
        """TXT ファイルの拡張子を返す。"""
        return ".txt"

    def write(self, result: TranscriptionResult, output_path: Path) -> None:
        """
        文字起こし結果を TXT ファイルに書き出す。

        Args:
            result: 書き出す文字起こし結果。
            output_path: 書き出し先のファイルパス。

        Raises:
            IOError: ファイル書き込みに失敗した場合。
        """
        output_path.parent.mkdir(parents=True, exist_ok=True)
        with output_path.open(mode="w", encoding=TXT_ENCODING) as f:
            f.write(HEADER_SEPARATOR + "\n")
            f.write(f"ファイル: {result.source_path.name}\n")
            f.write(f"言語: {result.language}\n")
            f.write(HEADER_SEPARATOR + "\n\n")
            f.write(result.full_text)
            f.write("\n")