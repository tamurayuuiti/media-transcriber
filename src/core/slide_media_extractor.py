"""
スライド内メディア抽出モジュール。

PowerPoint ファイル（PPTX / PPSX）に埋め込まれた音声・動画を、
スライド順・再生順に一時ディレクトリへ取り出す。

PPTX / PPSX の実体は ZIP であり、編集制限は中身を暗号化しないため、
制限の解除や動画への変換をせずに読み取れる。
「開くパスワード」付きのファイルは暗号化されているため対象外とする。
"""

from __future__ import annotations

import posixpath
import shutil
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Generator

from config.settings import FALLBACK_AUDIO_DURATION_SECONDS
from utils.logger import get_logger

logger = get_logger("core.slide_media_extractor")

_PRESENTATION_PART: str = "ppt/presentation.xml"

#: メディアを参照する要素。埋め込み（p14:media）を、互換用のリンク参照より優先する。
_MEDIA_REFERENCE_TAGS: tuple[str, ...] = (
    "media",
    "audioFile",
    "videoFile",
    "wavAudioFile",
)


@dataclass(frozen=True)
class SlideMedia:
    """
    スライドから取り出したメディア1件分の情報。

    Attributes:
        slide_number: スライド番号（1始まり。非表示スライドも数える）。
        path: 取り出した一時ファイルのパス。
        duration_seconds: 長さ（秒）。
    """

    slide_number: int
    path: Path
    duration_seconds: float


@dataclass(frozen=True)
class SlideMediaExtraction:
    """
    メディア抽出の結果。

    Attributes:
        media: スライド順・再生順に並んだメディア。
        unavailable_slides: 外部リンクなどで取り出せないメディアを含むスライド番号。
    """

    media: tuple[SlideMedia, ...]
    unavailable_slides: tuple[int, ...]


@contextmanager
def extract_slide_media_to_temp(
    slide_path: Path,
) -> Generator[SlideMediaExtraction, None, None]:
    """
    音声を含む埋め込みメディアを一時ディレクトリへ取り出す。

    非表示スライドと、音声トラックのない動画は除外する。
    コンテキストを抜けると一時ファイルは自動削除される。

    Args:
        slide_path: PPTX / PPSX ファイルのパス。

    Yields:
        抽出結果。

    Raises:
        ValueError: ファイルを読み込めない場合、または文字起こしできる音声がない場合。
    """
    if not zipfile.is_zipfile(slide_path):
        raise ValueError(
            "PowerPoint ファイルとして読み込めません。"
            "「開くパスワード」付きのファイルは対象外です。"
        )

    with tempfile.TemporaryDirectory(prefix="slide_media_") as temp_dir:
        try:
            with zipfile.ZipFile(slide_path) as archive:
                extraction = _extract_all(archive, Path(temp_dir))
        except (KeyError, ET.ParseError, zipfile.BadZipFile) as exc:
            raise ValueError(
                f"PowerPoint ファイルの構造を読み取れませんでした: {exc}"
            ) from exc

        if not extraction.media:
            message = "文字起こしできる音声がスライドに見つかりませんでした。"
            if extraction.unavailable_slides:
                message += format_unavailable_slides(extraction.unavailable_slides)
            raise ValueError(message)

        logger.info(
            "スライド内メディア抽出完了: %s (%d 件)",
            slide_path.name,
            len(extraction.media),
        )
        yield extraction


def format_unavailable_slides(slide_numbers: tuple[int, ...]) -> str:
    """取り出せなかったメディアについての、利用者向けメッセージを返す。"""
    numbers = ", ".join(str(number) for number in slide_numbers)
    return (
        f"スライド {numbers} に、ファイル内に埋め込まれていない"
        "音声・動画があります（文字起こしの対象外）。"
    )


def _extract_all(archive: zipfile.ZipFile, temp_dir: Path) -> SlideMediaExtraction:
    """全スライドを順に調べ、音声を含むメディアを temp_dir へ取り出す。"""
    members = set(archive.namelist())
    media: list[SlideMedia] = []
    unavailable_slides: list[int] = []

    for slide_number, slide_part in enumerate(_list_slide_parts(archive), start=1):
        slide = ET.fromstring(archive.read(slide_part))
        if slide.get("show") in ("0", "false"):
            logger.info("非表示スライドをスキップ: %d", slide_number)
            continue

        targets = _read_relationships(archive, slide_part)
        for index, rel_id in enumerate(_list_media_rel_ids(slide), start=1):
            member = targets.get(rel_id)
            if member is None or member not in members:
                logger.warning(
                    "埋め込まれていないメディアをスキップ: スライド %d", slide_number
                )
                if slide_number not in unavailable_slides:
                    unavailable_slides.append(slide_number)
                continue

            suffix = posixpath.splitext(member)[1]
            path = temp_dir / f"slide{slide_number:03d}_{index:02d}{suffix}"
            with archive.open(member) as source, path.open("wb") as destination:
                shutil.copyfileobj(source, destination)

            duration = _probe_audio_duration(path, slide_number)
            if duration is None:
                logger.info("音声のない動画をスキップ: スライド %d", slide_number)
                path.unlink()
                continue
            media.append(SlideMedia(slide_number, path, duration))

    return SlideMediaExtraction(tuple(media), tuple(unavailable_slides))


def _list_slide_parts(archive: zipfile.ZipFile) -> list[str]:
    """表示順に並んだスライドの ZIP 内パスを返す。"""
    presentation = ET.fromstring(archive.read(_PRESENTATION_PART))
    targets = _read_relationships(archive, _PRESENTATION_PART)
    parts: list[str] = []
    for slide_id in presentation.iterfind("{*}sldIdLst/{*}sldId"):
        part = targets.get(_relationship_id(slide_id) or "")
        if part is None:
            raise KeyError("スライドの参照先がありません")
        parts.append(part)
    return parts


def _read_relationships(archive: zipfile.ZipFile, part: str) -> dict[str, str | None]:
    """
    パーツの関連付けを「ID → ZIP 内パス」の辞書で返す。

    ファイル外を指す関連付けの値は None とする。
    """
    directory, name = posixpath.split(part)
    rels_part = f"{directory}/_rels/{name}.rels"
    if rels_part not in archive.namelist():
        return {}

    targets: dict[str, str | None] = {}
    for rel in ET.fromstring(archive.read(rels_part)).iterfind("{*}Relationship"):
        if rel.get("TargetMode") == "External":
            targets[rel.get("Id", "")] = None
        else:
            # Target が "/" 始まりの場合、join はそれを ZIP ルートからの絶対パスとして扱う
            joined = posixpath.join("/" + directory, rel.get("Target", ""))
            targets[rel.get("Id", "")] = posixpath.normpath(joined).lstrip("/")
    return targets


def _list_media_rel_ids(slide: ET.Element) -> list[str]:
    """
    スライド上のメディアの関連付け ID を再生順に返す。

    アニメーションの再生命令に現れる順を優先し、残りは図形の並び順とする。
    図形に紐づかない画面切り替えの効果音などは含めない。
    """
    rel_id_by_shape: dict[str, str] = {}
    for element in slide.iter():
        shape = element.find("{*}cNvPr")
        properties = element.find("{*}nvPr")
        if shape is None or properties is None:
            continue
        rel_id = _find_media_rel_id(properties)
        if rel_id is not None:
            rel_id_by_shape.setdefault(shape.get("id", ""), rel_id)

    played_shapes = [
        target.get("spid", "")
        for command in slide.iterfind("{*}timing//{*}cmd")
        if command.get("cmd", "").startswith("play")
        for target in command.iterfind(".//{*}spTgt")
    ]
    ordered = [
        rel_id_by_shape[shape_id]
        for shape_id in [*played_shapes, *rel_id_by_shape]
        if shape_id in rel_id_by_shape
    ]
    return list(dict.fromkeys(ordered))


def _find_media_rel_id(properties: ET.Element) -> str | None:
    """図形のプロパティから、メディアを指す関連付け ID を探す。"""
    for tag in _MEDIA_REFERENCE_TAGS:
        for reference in properties.iterfind(f".//{{*}}{tag}"):
            rel_id = _relationship_id(reference)
            if rel_id is not None:
                return rel_id
    return None


def _relationship_id(element: ET.Element) -> str | None:
    """要素の r:id / r:embed / r:link 属性の値を返す。"""
    for name, value in element.attrib.items():
        if name.startswith("{") and name.endswith(("}id", "}embed", "}link")):
            return value
    return None


def _probe_audio_duration(path: Path, slide_number: int) -> float | None:
    """
    メディアの長さ（秒）を返す。音声トラックがない場合は None を返す。

    文字起こしと同じデコーダ（PyAV、faster-whisper の依存）で調べることで、
    読めないメディアを時間のかかる文字起こしの前に検出する。

    Raises:
        ValueError: メディアを読み込めない場合。
    """
    import av

    try:
        with av.open(str(path)) as container:
            if not container.streams.audio:
                return None
            if container.duration:
                return container.duration / 1_000_000
    except av.FFmpegError as exc:
        raise ValueError(
            f"スライド {slide_number} の音声・動画を読み込めません: {exc}"
        ) from exc
    return FALLBACK_AUDIO_DURATION_SECONDS
