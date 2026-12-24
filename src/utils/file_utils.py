"""
ファイル操作ユーティリティモジュール。

ファイルパス解決・拡張子検証・安全な保存パス生成などを提供する。
"""

from __future__ import annotations

from pathlib import Path

from config.settings import (
    DUPLICATE_FILE_SUFFIX_FORMAT,
    SUPPORTED_AUDIO_EXTENSIONS,
    SUPPORTED_EXTENSIONS,
    SUPPORTED_SLIDE_EXTENSIONS,
    SUPPORTED_VIDEO_EXTENSIONS,
)


def is_supported_file(path: Path) -> bool:
    """
    ファイルが対応形式かどうかを判定する。

    Args:
        path: 判定対象のファイルパス。

    Returns:
        対応形式であれば True。
    """
    return path.suffix.lower() in SUPPORTED_EXTENSIONS


def is_audio_file(path: Path) -> bool:
    """
    ファイルが音声ファイルかどうかを判定する。

    Args:
        path: 判定対象のファイルパス。

    Returns:
        音声ファイルであれば True。
    """
    return path.suffix.lower() in SUPPORTED_AUDIO_EXTENSIONS


def is_video_file(path: Path) -> bool:
    """
    ファイルが動画ファイルかどうかを判定する。

    Args:
        path: 判定対象のファイルパス。

    Returns:
        動画ファイルであれば True。
    """
    return path.suffix.lower() in SUPPORTED_VIDEO_EXTENSIONS


def is_slide_file(path: Path) -> bool:
    """
    ファイルがスライド（PowerPoint）ファイルかどうかを判定する。

    Args:
        path: 判定対象のファイルパス。

    Returns:
        スライドファイルであれば True。
    """
    return path.suffix.lower() in SUPPORTED_SLIDE_EXTENSIONS


def resolve_safe_output_path(output_dir: Path, stem: str, suffix: str) -> Path:
    """
    同名ファイルが存在する場合に連番を付与した安全なパスを返す。

    例: output.txt が存在する場合 → output_1.txt, output_2.txt ...

    Args:
        output_dir: 出力先ディレクトリ。
        stem: ファイル名（拡張子なし）。
        suffix: 拡張子（ドット込み、例: ".txt"）。

    Returns:
        衝突しないファイルパス。
    """
    candidate = output_dir / f"{stem}{suffix}"
    if not candidate.exists():
        return candidate

    index = 1
    while True:
        numbered_stem = stem + DUPLICATE_FILE_SUFFIX_FORMAT.format(index=index)
        candidate = output_dir / f"{numbered_stem}{suffix}"
        if not candidate.exists():
            return candidate
        index += 1


def ensure_directory(path: Path) -> None:
    """
    ディレクトリが存在しない場合は作成する。

    Args:
        path: 作成するディレクトリパス。
    """
    path.mkdir(parents=True, exist_ok=True)


def validate_file_exists(path: Path) -> None:
    """
    ファイルが存在することを検証する。

    Args:
        path: 検証対象のファイルパス。

    Raises:
        FileNotFoundError: ファイルが存在しない場合。
    """
    if not path.exists():
        raise FileNotFoundError(f"ファイルが見つかりません: {path}")
    if not path.is_file():
        raise ValueError(f"パスがファイルではありません: {path}")