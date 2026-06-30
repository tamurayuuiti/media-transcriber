"""
進捗・ステータスパネルモジュール。

処理中のファイル名・ステータスメッセージ・プログレスバー・
経過時間・推定残り時間・完了ログを表示する。
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Callable

import customtkinter as ctk

from config.settings import PROGRESS_POLL_INTERVAL_MS
from utils.logger import get_logger

logger = get_logger("gui.progress_panel")

#: 経過時間表示フォーマット
TIME_FORMAT: str = "{h:02d}:{m:02d}:{s:02d}"

#: フェーズ名 → 表示用日本語ラベル
PHASE_DISPLAY_LABELS: dict[str, str] = {
    "model_load": "モデルロード中",
    "audio_extract": "音声抽出中",
    "transcribe": "文字起こし中",
    "write": "書き出し中",
}


def _format_elapsed(seconds: float) -> str:
    """
    秒数を HH:MM:SS 形式の文字列に変換する。

    Args:
        seconds: 変換する秒数。

    Returns:
        HH:MM:SS 形式の文字列。
    """
    s = int(seconds)
    h, remainder = divmod(s, 3600)
    m, sec = divmod(remainder, 60)
    return TIME_FORMAT.format(h=h, m=m, s=sec)


class ProgressPanel(ctk.CTkFrame):
    """
    処理進捗を表示するパネル。

    処理開始・停止・進捗更新・ログ追記メソッドを公開する。

    残り時間は Pipeline 側のフェーズベース推定（core.progress_estimator）が
    計算した値をそのまま表示するだけであり、このクラス自体は推定ロジックを
    持たない（UI 層の責務を「表示」のみに保つ）。

    Attributes:
        _start_time: 処理開始時刻（monotonic）。
        _total_files: 全ファイル数。
        _completed_files: 完了ファイル数。
        _current_phase: 現在のフェーズ名。
        _remaining_seconds: Pipeline から通知された推定残り時間（秒）。None は未推定。
        _timer_after_id: after() で登録したタイマー ID。
    """

    def __init__(
        self,
        master: ctk.CTk | ctk.CTkFrame,
        **kwargs,
    ) -> None:
        """
        ProgressPanel を初期化する。

        Args:
            master: 親ウィジェット。
            **kwargs: CTkFrame に渡す追加引数。
        """
        super().__init__(master, **kwargs)
        self._start_time: float = 0.0
        self._total_files: int = 0
        self._completed_files: int = 0
        self._current_phase: str = ""
        self._remaining_seconds: float | None = None
        self._timer_after_id: str | None = None
        self._build_ui()

    def _build_ui(self) -> None:
        """UI コンポーネントを構築する。"""
        self.grid_columnconfigure(0, weight=1)

        # --- 現在のファイル ---
        ctk.CTkLabel(
            self,
            text="処理状況",
            font=ctk.CTkFont(size=13, weight="bold"),
        ).grid(row=0, column=0, sticky="w", padx=12, pady=(10, 4))

        info_frame = ctk.CTkFrame(self, fg_color="transparent")
        info_frame.grid(row=1, column=0, sticky="ew", padx=12, pady=2)
        info_frame.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(
            info_frame, text="ファイル:", font=ctk.CTkFont(size=12)
        ).grid(row=0, column=0, sticky="w", padx=(0, 8))
        self._current_file_label = ctk.CTkLabel(
            info_frame,
            text="—",
            font=ctk.CTkFont(size=12),
            anchor="w",
        )
        self._current_file_label.grid(row=0, column=1, sticky="w")

        ctk.CTkLabel(
            info_frame, text="フェーズ:", font=ctk.CTkFont(size=12)
        ).grid(row=1, column=0, sticky="w", padx=(0, 8), pady=(2, 0))
        self._phase_label = ctk.CTkLabel(
            info_frame,
            text="—",
            font=ctk.CTkFont(size=12),
            anchor="w",
        )
        self._phase_label.grid(row=1, column=1, sticky="w", pady=(2, 0))

        ctk.CTkLabel(
            info_frame, text="状態:", font=ctk.CTkFont(size=12)
        ).grid(row=2, column=0, sticky="w", padx=(0, 8), pady=(2, 0))
        self._status_label = ctk.CTkLabel(
            info_frame,
            text="待機中",
            font=ctk.CTkFont(size=12),
            anchor="w",
            text_color="#4DA6FF",
        )
        self._status_label.grid(row=2, column=1, sticky="w", pady=(2, 0))

        # --- プログレスバー ---
        self._progress_bar = ctk.CTkProgressBar(self)
        self._progress_bar.grid(
            row=2, column=0, sticky="ew", padx=12, pady=(8, 4)
        )
        self._progress_bar.set(0)

        self._progress_label = ctk.CTkLabel(
            self,
            text="0 / 0",
            font=ctk.CTkFont(size=11),
            text_color="gray",
        )
        self._progress_label.grid(row=3, column=0, sticky="e", padx=12)

        # --- 時間表示 ---
        time_frame = ctk.CTkFrame(self, fg_color="transparent")
        time_frame.grid(row=4, column=0, sticky="ew", padx=12, pady=(4, 8))

        ctk.CTkLabel(
            time_frame, text="経過時間:", font=ctk.CTkFont(size=12)
        ).pack(side="left")
        self._elapsed_label = ctk.CTkLabel(
            time_frame, text="00:00:00", font=ctk.CTkFont(size=12, family="monospace")
        )
        self._elapsed_label.pack(side="left", padx=(4, 24))

        ctk.CTkLabel(
            time_frame, text="推定残り:", font=ctk.CTkFont(size=12)
        ).pack(side="left")
        self._remaining_label = ctk.CTkLabel(
            time_frame, text="—", font=ctk.CTkFont(size=12, family="monospace")
        )
        self._remaining_label.pack(side="left", padx=4)

        # --- ログ出力エリア ---
        ctk.CTkLabel(
            self,
            text="処理ログ",
            font=ctk.CTkFont(size=13, weight="bold"),
        ).grid(row=5, column=0, sticky="w", padx=12, pady=(8, 4))

        self._log_box = ctk.CTkTextbox(
            self,
            height=180,
            font=ctk.CTkFont(size=11, family="monospace"),
            state="disabled",
        )
        self._log_box.grid(row=6, column=0, sticky="nsew", padx=12, pady=(0, 10))
        self.grid_rowconfigure(6, weight=1)

    # ------------------------------------------------------------------
    # 公開 API（Pipeline コールバックから呼ばれる）
    # ------------------------------------------------------------------

    def on_processing_start(self, total_files: int) -> None:
        """
        全ファイル処理開始時に呼ぶ。タイマーをリセットして開始する。

        Args:
            total_files: 処理する全ファイル数。
        """
        self._total_files = total_files
        self._completed_files = 0
        self._start_time = time.monotonic()
        self._progress_bar.set(0)
        self._update_progress_label()
        self._start_timer()
        self.append_log("=== 処理開始 ===")
        logger.debug("進捗パネル: 処理開始 (合計 %d 件)", total_files)

    def on_processing_end(self) -> None:
        """全ファイル処理完了時に呼ぶ。タイマーを停止する。"""
        self._stop_timer()
        self._status_label.configure(text="完了", text_color="#4CAF50")
        self._current_file_label.configure(text="—")
        self.append_log("=== 処理完了 ===")
        logger.debug("進捗パネル: 処理完了")

    def update_status(self, message: str) -> None:
        """
        ステータスラベルのテキストを更新する。

        Args:
            message: 表示するステータスメッセージ。
        """
        self._status_label.configure(text=message, text_color="#4DA6FF")
        self.append_log(message)

    def update_current_file(self, file_path: Path, index: int, total: int) -> None:
        """
        現在処理中のファイル情報を更新する。

        Args:
            file_path: 処理中のファイルパス。
            index: 現在のインデックス（1始まり）。
            total: 全ファイル数。
        """
        self._current_file_label.configure(text=file_path.name)
        self._completed_files = index - 1
        self._update_progress_label()
        self.append_log(f"[{index}/{total}] {file_path.name}")

    def update_progress(self, ratio: float) -> None:
        """
        プログレスバーの値を更新する。

        ratio は「現在処理中の1ファイル内でのフェーズベース進捗率」を表す
        （core.pipeline.PipelineCallbacks.on_progress のドキュメント参照）。
        ファイル完了数の算出には使用しない
        （ファイル件数の進捗は update_current_file が個別に管理する）。

        Args:
            ratio: 進捗率（0.0〜1.0）。
        """
        self._progress_bar.set(ratio)

    def update_phase(self, phase: str) -> None:
        """
        現在の処理フェーズ表示を更新する。

        Args:
            phase: フェーズ名（"model_load" / "audio_extract" / "transcribe" / "write"）。
        """
        self._current_phase = phase
        label = PHASE_DISPLAY_LABELS.get(phase, phase)
        self._phase_label.configure(text=label)

    def update_eta(self, seconds: float | None) -> None:
        """
        推定残り時間を更新する。

        計算ロジックは持たず、Pipeline 側（core.progress_estimator）が
        フェーズベース・音声長ベースで計算した値をそのまま表示する。

        Args:
            seconds: 推定残り時間（秒）。推定不能な場合は None。
        """
        self._remaining_seconds = seconds

    def append_log(self, message: str) -> None:
        """
        ログエリアにメッセージを追記する。

        Args:
            message: 追記するメッセージ。
        """
        timestamp = time.strftime("%H:%M:%S")
        self._log_box.configure(state="normal")
        self._log_box.insert("end", f"[{timestamp}] {message}\n")
        self._log_box.see("end")
        self._log_box.configure(state="disabled")

    def reset(self) -> None:
        """パネルを初期状態にリセットする。"""
        self._stop_timer()
        self._progress_bar.set(0)
        self._status_label.configure(text="待機中", text_color="#4DA6FF")
        self._current_file_label.configure(text="—")
        self._phase_label.configure(text="—")
        self._elapsed_label.configure(text="00:00:00")
        self._remaining_label.configure(text="—")
        self._progress_label.configure(text="0 / 0")
        self._log_box.configure(state="normal")
        self._log_box.delete("1.0", "end")
        self._log_box.configure(state="disabled")
        self._total_files = 0
        self._completed_files = 0
        self._current_phase = ""
        self._remaining_seconds = None

    # ------------------------------------------------------------------
    # タイマー制御
    # ------------------------------------------------------------------

    def _start_timer(self) -> None:
        """経過時間・推定残り時間の定期更新タイマーを開始する。"""
        self._stop_timer()
        self._tick()

    def _stop_timer(self) -> None:
        """タイマーを停止する。"""
        if self._timer_after_id is not None:
            self.after_cancel(self._timer_after_id)
            self._timer_after_id = None

    def _tick(self) -> None:
        """
        タイマーコールバック。経過時間表示を更新し、推定残り時間を表示する。

        残り時間の計算は一切行わない。Pipeline 側のフェーズベース推定
        （core.progress_estimator.FileProgressEstimator）が update_eta() 経由で
        渡してきた値を、ここでは単に整形して表示するだけである
        （UI 層はロジックを持たず表示に専念するという既存の責務分担を維持）。
        """
        elapsed = time.monotonic() - self._start_time
        self._elapsed_label.configure(text=_format_elapsed(elapsed))

        if self._remaining_seconds is not None:
            self._remaining_label.configure(
                text=_format_elapsed(self._remaining_seconds)
            )
        else:
            self._remaining_label.configure(text="計算中...")

        self._timer_after_id = self.after(PROGRESS_POLL_INTERVAL_MS, self._tick)

    def _update_progress_label(self) -> None:
        """進捗テキストラベルを更新する。"""
        self._progress_label.configure(
            text=f"{self._completed_files} / {self._total_files}"
        )