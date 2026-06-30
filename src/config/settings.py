"""
アプリケーション設定モジュール。

AppSettings dataclass で全設定を一元管理する。
将来的に JSON / TOML への永続化もここに実装する。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

#: プロジェクトルート（media-transcriber/）。
#: このファイルは src/config/settings.py に位置するため3階層上。
_PROJECT_ROOT: Path = Path(__file__).resolve().parent.parent.parent

# ---------------------------------------------------------------------------
# 定数
# ---------------------------------------------------------------------------

#: 対応音声拡張子
SUPPORTED_AUDIO_EXTENSIONS: frozenset[str] = frozenset(
    {".mp3", ".wav", ".m4a", ".flac", ".aac", ".ogg"}
)

#: 対応動画拡張子
SUPPORTED_VIDEO_EXTENSIONS: frozenset[str] = frozenset(
    {".mp4", ".mov", ".mkv", ".avi", ".webm"}
)

#: 全対応拡張子
SUPPORTED_EXTENSIONS: frozenset[str] = (
    SUPPORTED_AUDIO_EXTENSIONS | SUPPORTED_VIDEO_EXTENSIONS
)

#: ファイル選択ダイアログ用フィルタ文字列
FILE_DIALOG_FILETYPES: list[tuple[str, str]] = [
    (
        "音声・動画ファイル",
        " ".join(f"*{ext}" for ext in sorted(SUPPORTED_EXTENSIONS)),
    ),
    ("音声ファイル", " ".join(f"*{ext}" for ext in sorted(SUPPORTED_AUDIO_EXTENSIONS))),
    ("動画ファイル", " ".join(f"*{ext}" for ext in sorted(SUPPORTED_VIDEO_EXTENSIONS))),
    ("すべてのファイル", "*.*"),
]

#: 利用可能な Whisper モデルサイズ
WhisperModelSize = Literal["tiny", "base", "small", "medium", "large-v2", "large-v3"]

#: 利用可能な出力フォーマット（将来拡張用）
OutputFormat = Literal["txt", "srt", "vtt", "json"]

#: デフォルト出力ディレクトリ名
DEFAULT_OUTPUT_DIR_NAME: str = "output"

#: デフォルト入力ディレクトリ（ファイル選択ダイアログの初期表示先）
DEFAULT_INPUT_DIR: Path = _PROJECT_ROOT / "input"

#: デフォルト Whisper モデル（日本語精度と速度のバランス）
DEFAULT_MODEL_SIZE: WhisperModelSize = "medium"

#: デフォルト出力フォーマット
DEFAULT_OUTPUT_FORMAT: OutputFormat = "txt"

#: ログファイル名
LOG_FILE_NAME: str = "transcriber.log"

#: 一時ファイルディレクトリ名
TEMP_DIR_NAME: str = ".tmp_audio"

#: FFmpeg 音声抽出パラメータ
FFMPEG_AUDIO_CODEC: str = "pcm_s16le"
FFMPEG_SAMPLE_RATE: int = 16000
FFMPEG_CHANNELS: int = 1

#: 同名ファイル存在時の連番フォーマット
DUPLICATE_FILE_SUFFIX_FORMAT: str = "_{index}"

#: GUI ウィンドウデフォルトサイズ
WINDOW_DEFAULT_WIDTH: int = 900
WINDOW_DEFAULT_HEIGHT: int = 680
WINDOW_MIN_WIDTH: int = 700
WINDOW_MIN_HEIGHT: int = 500

#: 進捗更新間隔（ミリ秒）
PROGRESS_POLL_INTERVAL_MS: int = 100


# ---------------------------------------------------------------------------
# 設定クラス
# ---------------------------------------------------------------------------


@dataclass
class AppSettings:
    """
    アプリケーション全体の設定を保持する dataclass。

    将来的には from_file() / save() を追加して JSON/TOML 永続化に対応する。

    Attributes:
        model_size: 使用する Whisper モデルサイズ。
        output_dir: 文字起こし結果の保存先ディレクトリ。
        output_format: 出力フォーマット。
        device: 推論デバイス。"auto" の場合は実行時に自動判定する。
        language: 文字起こし言語コード。
        compute_type: Faster-Whisper の量子化タイプ。
        beam_size: ビームサーチのサイズ。
    """

    model_size: WhisperModelSize = DEFAULT_MODEL_SIZE
    output_dir: Path = field(
        default_factory=lambda: _PROJECT_ROOT / DEFAULT_OUTPUT_DIR_NAME
    )
    output_format: OutputFormat = DEFAULT_OUTPUT_FORMAT
    device: Literal["auto", "cuda", "cpu"] = "auto"
    language: str = "ja"
    compute_type: str = "float16"
    beam_size: int = 5

    def resolve_device(self) -> Literal["cuda", "cpu"]:
        """
        実際に使用するデバイスを解決して返す。

        "auto" の場合は CUDA 可用性を確認し、利用できなければ CPU を返す。

        Returns:
            解決済みデバイス文字列。
        """
        if self.device != "auto":
            return self.device  # type: ignore[return-value]

        try:
            import torch

            return "cuda" if torch.cuda.is_available() else "cpu"
        except ImportError:
            return "cpu"

    def resolve_compute_type(self, device: str) -> str:
        """
        デバイスに応じた compute_type を解決して返す。

        CPU では float16 が非対応のため int8 にフォールバックする。

        Args:
            device: 解決済みデバイス文字列。

        Returns:
            使用する compute_type 文字列。
        """
        if device == "cpu" and self.compute_type == "float16":
            return "int8"
        return self.compute_type