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


@dataclass(frozen=True)
class ModelChoice:
    """
    GUI のモデル選択肢1件分の情報を表す不変データクラス。

    Attributes:
        model_size: WhisperModelSize として渡される実際の値。
        display_name: GUI に表示する短い名前。
        description: GUI に表示する一言説明（速度・精度のトレードオフ）。
    """

    model_size: WhisperModelSize
    display_name: str
    description: str


#: GUI に表示するモデル選択肢一覧。
#:
#: ここに1件追加するだけで GUI 側のドロップダウンに自動反映される
#: （gui/app.py 側はこの定義を参照するのみで、選択肢を直接ハードコードしない）。
#: 例えば "turbo" 系モデルを追加したい場合もこのリストへの追記のみで完結する。
WHISPER_MODEL_CHOICES: tuple[ModelChoice, ...] = (
    ModelChoice(
        model_size="small",
        display_name="small（高速・低精度）",
        description="高速・簡易用途向け。短い音声の下書きや動作確認に最適です。",
    ),
    ModelChoice(
        model_size="medium",
        display_name="medium（バランス・推奨）",
        description="速度と精度のバランスが良く、通常利用で推奨される標準モデルです。",
    ),
    ModelChoice(
        model_size="large-v3",
        display_name="large-v3（高精度・重い）",
        description="最高精度ですが処理は重くなります。重要な書き起こし向けです。",
    ),
)

#: display_name → ModelChoice の逆引き辞書（GUI のドロップダウン選択値から復元する用途）
_MODEL_CHOICE_BY_DISPLAY_NAME: dict[str, ModelChoice] = {
    choice.display_name: choice for choice in WHISPER_MODEL_CHOICES
}


def get_model_choice_by_display_name(display_name: str) -> ModelChoice:
    """
    表示名から ModelChoice を逆引きする。

    Args:
        display_name: GUI のドロップダウンに表示されている文字列。

    Returns:
        対応する ModelChoice。

    Raises:
        ValueError: 未知の表示名が指定された場合。
    """
    choice = _MODEL_CHOICE_BY_DISPLAY_NAME.get(display_name)
    if choice is None:
        raise ValueError(f"未知のモデル表示名です: '{display_name}'")
    return choice


#: 利用可能な出力フォーマット（将来拡張用）
OutputFormat = Literal["txt", "srt", "vtt", "json"]

#: デフォルト出力ディレクトリ名
DEFAULT_OUTPUT_DIR_NAME: str = "output"

#: デフォルト入力ディレクトリ（ファイル選択ダイアログの初期表示先）
DEFAULT_INPUT_DIR: Path = _PROJECT_ROOT / "input"

#: アプリケーション起動時の初期モデル選択値。
#: 実行時にユーザーが GUI から変更した場合はこの値は使用されない
#: （実行時の値は GUI → AppSettings のコピー → Pipeline → Transcriber の順に渡される）。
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