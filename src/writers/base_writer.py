"""
出力ライター抽象基底クラスモジュール。

新しい出力形式を追加する場合は BaseWriter を継承し、
write() メソッドを実装するだけでよい。

将来の拡張例:
    class SrtWriter(BaseWriter): ...
    class VttWriter(BaseWriter): ...
    class JsonWriter(BaseWriter): ...
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence


@dataclass(frozen=True)
class TranscriptionSegment:
    """
    文字起こしの1セグメントを表す不変データクラス。

    Attributes:
        start: セグメント開始時間（秒）。
        end: セグメント終了時間（秒）。
        text: 文字起こしテキスト。
        slide_number: 元のスライド番号（スライド以外のファイルでは None）。
    """

    start: float
    end: float
    text: str
    slide_number: int | None = None


@dataclass(frozen=True)
class TranscriptionResult:
    """
    文字起こし全体の結果を表す不変データクラス。

    Attributes:
        source_path: 元ファイルパス。
        language: 検出された言語コード。
        segments: セグメントのシーケンス。
    """

    source_path: Path
    language: str
    segments: Sequence[TranscriptionSegment]

    @property
    def full_text(self) -> str:
        """全セグメントを結合したテキストを返す。スライドの変わり目には見出しを入れる。"""
        lines: list[str] = []
        current_slide: int | None = None
        for seg in self.segments:
            if seg.slide_number != current_slide:
                current_slide = seg.slide_number
                if lines:
                    lines.append("")
                lines.append(f"[スライド {current_slide}]")
            lines.append(seg.text.strip())
        return "\n".join(lines)


class BaseWriter(ABC):
    """
    文字起こし結果を保存するライターの抽象基底クラス。

    サブクラスは file_extension と write() を実装すること。
    """

    @property
    @abstractmethod
    def file_extension(self) -> str:
        """
        出力ファイルの拡張子（ドット込み）を返す。

        Returns:
            拡張子文字列（例: ".txt", ".srt"）。
        """

    @abstractmethod
    def write(self, result: TranscriptionResult, output_path: Path) -> None:
        """
        文字起こし結果をファイルに書き出す。

        Args:
            result: 書き出す文字起こし結果。
            output_path: 書き出し先のファイルパス。

        Raises:
            IOError: ファイル書き込みに失敗した場合。
        """