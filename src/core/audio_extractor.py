"""
音声抽出モジュール。

FFmpeg を使用して動画ファイルから音声を WAV 形式で抽出する。
一時ファイルはコンテキストマネージャで自動削除される。
"""

from __future__ import annotations

import subprocess
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import Generator

from config.settings import (
    FFMPEG_AUDIO_CODEC,
    FFMPEG_CHANNELS,
    FFMPEG_SAMPLE_RATE,
)
from utils.logger import get_logger

logger = get_logger("core.audio_extractor")

#: FFmpeg コマンド名
FFMPEG_COMMAND: str = "ffmpeg"

#: 抽出音声の一時ファイル拡張子
TEMP_AUDIO_EXTENSION: str = ".wav"


@contextmanager
def extract_audio_to_temp(video_path: Path) -> Generator[Path, None, None]:
    """
    動画ファイルから音声を抽出し、一時 WAV ファイルのパスを yield する。

    コンテキストを抜けると一時ファイルは自動削除される。

    Args:
        video_path: 音声抽出元の動画ファイルパス。

    Yields:
        抽出した音声の一時 WAV ファイルパス。

    Raises:
        FileNotFoundError: FFmpeg が見つからない場合、または動画ファイルが存在しない場合。
        RuntimeError: FFmpeg の実行に失敗した場合。
    """
    if not video_path.exists():
        raise FileNotFoundError(f"動画ファイルが見つかりません: {video_path}")

    logger.info("音声抽出開始: %s", video_path.name)

    with tempfile.NamedTemporaryFile(
        suffix=TEMP_AUDIO_EXTENSION, delete=False
    ) as tmp_file:
        tmp_path = Path(tmp_file.name)

    try:
        _run_ffmpeg_extraction(video_path, tmp_path)
        logger.info("音声抽出完了: %s → %s", video_path.name, tmp_path.name)
        yield tmp_path
    finally:
        if tmp_path.exists():
            tmp_path.unlink()
            logger.debug("一時ファイル削除: %s", tmp_path)


def _run_ffmpeg_extraction(video_path: Path, output_path: Path) -> None:
    """
    FFmpeg を実行して音声を抽出する内部関数。

    Args:
        video_path: 入力動画ファイルパス。
        output_path: 出力 WAV ファイルパス。

    Raises:
        FileNotFoundError: FFmpeg が PATH に存在しない場合。
        RuntimeError: FFmpeg がゼロ以外の終了コードを返した場合。
    """
    command: list[str] = [
        FFMPEG_COMMAND,
        "-y",                              # 上書き確認なし
        "-i", str(video_path),             # 入力ファイル
        "-vn",                             # 映像ストリームを無視
        "-acodec", FFMPEG_AUDIO_CODEC,    # 音声コーデック
        "-ar", str(FFMPEG_SAMPLE_RATE),   # サンプリングレート
        "-ac", str(FFMPEG_CHANNELS),      # チャンネル数
        str(output_path),
    ]

    logger.debug("FFmpeg コマンド: %s", " ".join(command))

    try:
        result = subprocess.run(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
        )
    except FileNotFoundError as exc:
        raise FileNotFoundError(
            "FFmpeg が見つかりません。FFmpeg をインストールして PATH に追加してください。"
        ) from exc

    if result.returncode != 0:
        stderr_text = result.stderr.decode("utf-8", errors="replace")
        logger.error("FFmpeg エラー:\n%s", stderr_text)
        raise RuntimeError(
            f"FFmpeg の実行に失敗しました (終了コード: {result.returncode})。\n"
            f"詳細: {stderr_text[-500:]}"
        )