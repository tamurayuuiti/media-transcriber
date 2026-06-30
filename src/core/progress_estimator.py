"""
フェーズベース進捗・残り時間推定モジュール。

1ファイル処理を主軸とした残り時間推定を行う。
複数ファイル処理時は「現在処理中の1ファイル」の推定に専念し、
ファイル間の平均値には依存しない設計とする。

設計の要点:
    - 進捗バーは「モデルロード → 音声抽出 → 文字起こし → 書き出し」の
      4フェーズに区切られ、各フェーズが進捗バー全体の特定区間を占める
      （config.settings.PHASE_WEIGHTS）。
    - フェーズごとの所要時間は PhaseTimeModel として保持し、
      実測値で EMA（指数移動平均）更新することで、利用を重ねるごとに
      推定精度が向上する。
    - 文字起こしフェーズはセグメント単位の実測進捗（処理済み音声長 / 全音声長）
      で動的補正し、他フェーズより高精度な残り時間を出す。
"""

from __future__ import annotations

import json
from pathlib import Path

from config.settings import (
    DEFAULT_PHASE_TIME_MODEL,
    EMA_ALPHA,
    PHASE_TIME_MODEL_FILE_NAME,
    PHASE_WEIGHTS,
    PhaseTimeModel,
)
from utils.logger import get_logger

logger = get_logger("core.progress_estimator")

#: 文字起こしフェーズの実測進捗を計算する際の音声長下限（秒）。
#: 0除算を避けるための安全値。
_MIN_AUDIO_DURATION_SECONDS: float = 0.1


def load_phase_time_model(output_dir: Path) -> PhaseTimeModel:
    """
    永続化済みのフェーズ時間モデルを読み込む。

    前回までの実行で学習された EMA 値を引き継ぐことで、
    アプリケーション再起動後も推定精度が落ちないようにする。
    ファイルが存在しない・壊れている場合は初期値を返す
    （推定の失敗が処理全体を止めることはない）。

    Args:
        output_dir: モデルファイルを探索するディレクトリ（通常は出力先ディレクトリ）。

    Returns:
        読み込んだ、または初期値の PhaseTimeModel。
    """
    model_path = output_dir / PHASE_TIME_MODEL_FILE_NAME
    if not model_path.exists():
        return PhaseTimeModel(
            model_load_time=DEFAULT_PHASE_TIME_MODEL.model_load_time,
            audio_extract_time=DEFAULT_PHASE_TIME_MODEL.audio_extract_time,
            transcribe_time_per_minute=DEFAULT_PHASE_TIME_MODEL.transcribe_time_per_minute,
            write_time=DEFAULT_PHASE_TIME_MODEL.write_time,
        )

    try:
        data = json.loads(model_path.read_text(encoding="utf-8"))
        return PhaseTimeModel(
            model_load_time=float(data.get("model_load_time", DEFAULT_PHASE_TIME_MODEL.model_load_time)),
            audio_extract_time=float(data.get("audio_extract_time", DEFAULT_PHASE_TIME_MODEL.audio_extract_time)),
            transcribe_time_per_minute=float(
                data.get("transcribe_time_per_minute", DEFAULT_PHASE_TIME_MODEL.transcribe_time_per_minute)
            ),
            write_time=float(data.get("write_time", DEFAULT_PHASE_TIME_MODEL.write_time)),
        )
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        logger.warning("フェーズ時間モデルの読み込みに失敗しました（初期値を使用）: %s", exc)
        return PhaseTimeModel(
            model_load_time=DEFAULT_PHASE_TIME_MODEL.model_load_time,
            audio_extract_time=DEFAULT_PHASE_TIME_MODEL.audio_extract_time,
            transcribe_time_per_minute=DEFAULT_PHASE_TIME_MODEL.transcribe_time_per_minute,
            write_time=DEFAULT_PHASE_TIME_MODEL.write_time,
        )


def save_phase_time_model(output_dir: Path, model: PhaseTimeModel) -> None:
    """
    フェーズ時間モデルを永続化する。

    保存に失敗しても処理全体には影響させない（ログ警告のみ）。

    Args:
        output_dir: モデルファイルの保存先ディレクトリ。
        model: 保存する PhaseTimeModel。
    """
    model_path = output_dir / PHASE_TIME_MODEL_FILE_NAME
    try:
        data = {
            "model_load_time": model.model_load_time,
            "audio_extract_time": model.audio_extract_time,
            "transcribe_time_per_minute": model.transcribe_time_per_minute,
            "write_time": model.write_time,
        }
        model_path.write_text(
            json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    except OSError as exc:
        logger.warning("フェーズ時間モデルの保存に失敗しました: %s", exc)


def update_ema(old_avg: float, observed: float, alpha: float = EMA_ALPHA) -> float:
    """
    指数移動平均（EMA）で推定値を更新する。

    new_avg = old_avg * (1 - alpha) + observed * alpha

    Args:
        old_avg: これまでの推定平均値。
        observed: 直近の実測値。
        alpha: 平滑化係数（0〜1）。大きいほど直近の実測値を重視する。

    Returns:
        更新後の推定平均値。
    """
    return old_avg * (1.0 - alpha) + observed * alpha


class FileProgressEstimator:
    """
    1ファイル処理におけるフェーズベースの進捗・残り時間推定器。

    使い方:
        estimator = FileProgressEstimator(phase_model, is_video=True)
        estimator.set_audio_duration(180.0)  # 音声抽出後に判明した長さ

        ratio = estimator.phase_progress("model_load", 0.5)  # フェーズ内50%地点
        eta = estimator.estimate_remaining_seconds("model_load", 0.5)

    Attributes:
        _phase_model: フェーズ別の平均処理時間モデル（EMA更新の対象）。
        _is_video: 動画ファイルかどうか（音声ファイルなら audio_extract フェーズをスキップ）。
        _audio_duration_seconds: 音声長（秒）。音声抽出完了後に確定する。
    """

    def __init__(self, phase_model: PhaseTimeModel, is_video: bool) -> None:
        """
        FileProgressEstimator を初期化する。

        Args:
            phase_model: フェーズ別の平均処理時間モデル。
            is_video: 処理対象が動画ファイルかどうか。
        """
        self._phase_model = phase_model
        self._is_video = is_video
        self._audio_duration_seconds: float | None = None

    def set_audio_duration(self, seconds: float) -> None:
        """
        音声長を設定する。音声抽出フェーズ完了後（または音声ファイルの場合は最初）に呼ぶ。

        Args:
            seconds: 音声長（秒）。
        """
        self._audio_duration_seconds = max(seconds, _MIN_AUDIO_DURATION_SECONDS)

    def estimate_total_seconds(self) -> float:
        """
        要件③の式に基づき、1ファイルの総処理時間を推定する。

        total_time =
            model_load +
            audio_extract（音声ファイルの場合は0） +
            (transcribe_per_minute × 音声長(分)) +
            write

        Returns:
            推定総処理時間（秒）。音声長が未設定の場合は文字起こし部分を除いた概算値。
        """
        total = self._phase_model.model_load_time + self._phase_model.write_time
        if self._is_video:
            total += self._phase_model.audio_extract_time

        if self._audio_duration_seconds is not None:
            audio_minutes = self._audio_duration_seconds / 60.0
            total += self._phase_model.transcribe_time_per_minute * audio_minutes

        return total

    def phase_progress(self, phase: str, phase_local_ratio: float) -> float:
        """
        フェーズ内のローカル進捗率を、進捗バー全体の進捗率に変換する（要件④）。

        Args:
            phase: フェーズ名（"model_load" / "audio_extract" / "transcribe" / "write"）。
            phase_local_ratio: そのフェーズ内での進捗率（0.0〜1.0）。

        Returns:
            進捗バー全体に対する進捗率（0.0〜1.0）。
        """
        weight = PHASE_WEIGHTS[phase]
        clamped_local = max(0.0, min(1.0, phase_local_ratio))
        return weight.start_ratio + weight.span * clamped_local

    def estimate_remaining_seconds(
        self, phase: str, phase_local_ratio: float
    ) -> float:
        """
        現在のフェーズ・フェーズ内進捗から残り時間を推定する。

        Args:
            phase: 現在のフェーズ名。
            phase_local_ratio: 現在のフェーズ内での進捗率（0.0〜1.0）。

        Returns:
            推定残り時間（秒）。
        """
        total = self.estimate_total_seconds()
        overall_ratio = self.phase_progress(phase, phase_local_ratio)
        remaining_ratio = max(0.0, 1.0 - overall_ratio)
        return total * remaining_ratio

    def estimate_transcribe_remaining_seconds(
        self, processed_audio_seconds: float
    ) -> float:
        """
        文字起こしフェーズ専用の高精度残り時間推定（要件⑤）。

        Whisper のセグメント進行（処理済み音声長）を直接使うため、
        フェーズ全体の按分よりも実態に即した値になる。

        Args:
            processed_audio_seconds: これまでに処理済みのセグメントの終了時刻（秒）。

        Returns:
            文字起こしフェーズの推定残り時間（秒）。
        """
        if self._audio_duration_seconds is None:
            return self.estimate_remaining_seconds("transcribe", 0.0)

        remaining_audio = max(
            0.0, self._audio_duration_seconds - processed_audio_seconds
        )
        remaining_audio_minutes = remaining_audio / 60.0
        transcribe_remaining = (
            self._phase_model.transcribe_time_per_minute * remaining_audio_minutes
        )

        # 文字起こし後に残る書き出しフェーズの推定時間も加算する
        return transcribe_remaining + self._phase_model.write_time

    def record_observation(self, phase: str, observed_seconds: float) -> None:
        """
        フェーズの実測時間で内部モデルを EMA 更新する（要件⑥）。

        transcribe フェーズのみ「音声1分あたりの秒数」に正規化してから更新する。

        Args:
            phase: フェーズ名。
            observed_seconds: そのフェーズに実際にかかった時間（秒）。
        """
        if phase == "model_load":
            self._phase_model.model_load_time = update_ema(
                self._phase_model.model_load_time, observed_seconds
            )
        elif phase == "audio_extract":
            self._phase_model.audio_extract_time = update_ema(
                self._phase_model.audio_extract_time, observed_seconds
            )
        elif phase == "transcribe":
            if self._audio_duration_seconds and self._audio_duration_seconds > 0:
                observed_per_minute = observed_seconds / (
                    self._audio_duration_seconds / 60.0
                )
                self._phase_model.transcribe_time_per_minute = update_ema(
                    self._phase_model.transcribe_time_per_minute, observed_per_minute
                )
        elif phase == "write":
            self._phase_model.write_time = update_ema(
                self._phase_model.write_time, observed_seconds
            )
        else:
            logger.warning("未知のフェーズ名のため EMA 更新をスキップ: %s", phase)

    @property
    def audio_duration_seconds(self) -> float | None:
        """設定済みの音声長（秒）。未設定の場合は None。"""
        return self._audio_duration_seconds

    @property
    def phase_model(self) -> PhaseTimeModel:
        """更新後のフェーズ時間モデルを返す（永続化用）。"""
        return self._phase_model