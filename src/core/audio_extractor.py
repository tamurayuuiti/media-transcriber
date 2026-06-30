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
    FALLBACK_AUDIO_DURATION_SECONDS,
    FFMPEG_AUDIO_CODEC,
    FFMPEG_CHANNELS,
    FFMPEG_SAMPLE_RATE,
)
from utils.logger import get_logger

logger = get_logger("core.audio_extractor")

#: FFmpeg コマンド名
FFMPEG_COMMAND: str = "ffmpeg"

#: ffprobe コマンド名（FFmpeg に同梱される音声/動画解析ツール）
FFPROBE_COMMAND: str = "ffprobe"

#: 抽出音声の一時ファイル拡張子
TEMP_AUDIO_EXTENSION: str = ".wav"


def get_audio_duration_seconds(media_path: Path) -> float:
    """
    ffprobe を使用してメディアファイルの長さ（秒）を取得する。

    取得に失敗した場合（ffprobe 未インストール、解析不能なファイル等）は、
    例外を送出せず FALLBACK_AUDIO_DURATION_SECONDS を返す。
    残り時間推定はあくまで目安であり、ここで処理全体を止めるべきではないため。

    Args:
        media_path: 音声長を取得するメディアファイルパス（音声・動画どちらも可）。

    Returns:
        メディアの長さ（秒）。取得できない場合はフォールバック値。
    """
    command: list[str] = [
        FFPROBE_COMMAND,
        "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        str(media_path),
    ]

    try:
        result = subprocess.run(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
            timeout=10,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired) as exc:
        logger.warning(
            "ffprobe が利用できないため音声長取得をスキップします: %s", exc
        )
        return FALLBACK_AUDIO_DURATION_SECONDS

    if result.returncode != 0:
        logger.warning(
            "ffprobe が音声長の取得に失敗しました（フォールバック値を使用）: %s",
            result.stderr.decode("utf-8", errors="replace").strip(),
        )
        return FALLBACK_AUDIO_DURATION_SECONDS

    try:
        duration = float(result.stdout.decode("utf-8", errors="replace").strip())
    except ValueError:
        logger.warning(
            "ffprobe の出力を数値として解釈できませんでした（フォールバック値を使用）"
        )
        return FALLBACK_AUDIO_DURATION_SECONDS

    if duration <= 0:
        logger.warning("ffprobe が不正な音声長を返しました（フォールバック値を使用）")
        return FALLBACK_AUDIO_DURATION_SECONDS

    logger.debug("音声長取得: %s → %.1f秒", media_path.name, duration)
    return duration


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