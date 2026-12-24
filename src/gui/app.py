"""
メインアプリケーションウィンドウモジュール。

GUI の最上位クラス。
Pipeline とのブリッジ役を担い、スレッド制御も行う。
処理ロジックは core/ に委譲する。
"""

from __future__ import annotations

import threading
from dataclasses import replace
from pathlib import Path
from tkinter import messagebox

import customtkinter as ctk

from config.settings import (
    AppSettings,
    WHISPER_MODEL_CHOICES,
    WINDOW_DEFAULT_HEIGHT,
    WINDOW_DEFAULT_WIDTH,
    WINDOW_MIN_HEIGHT,
    WINDOW_MIN_WIDTH,
    get_model_choice_by_display_name,
)
from core import FileProcessingResult, PipelineCallbacks, TranscriptionPipeline
from gui.file_list_panel import FileListPanel
from gui.progress_panel import ProgressPanel
from utils.logger import get_logger

logger = get_logger("gui.app")

#: アプリケーションタイトル
APP_TITLE: str = "Whisper 文字起こしツール"

#: CustomTkinter テーマ
CTK_APPEARANCE: str = "dark"
CTK_COLOR_THEME: str = "blue"


class App(ctk.CTk):
    """
    メインアプリケーションウィンドウ。

    GUI コンポーネントを統合し、パイプラインとのブリッジとして機能する。

    Attributes:
        _settings: アプリケーション設定。
        _pipeline: 文字起こしパイプライン（処理中のみ生成）。
        _processing_thread: バックグラウンド処理スレッド。
        _file_list_panel: ファイル一覧パネル。
        _progress_panel: 進捗パネル。
    """

    def __init__(self, settings: AppSettings) -> None:
        """
        App を初期化する。

        Args:
            settings: アプリケーション設定。
        """
        ctk.set_appearance_mode(CTK_APPEARANCE)
        ctk.set_default_color_theme(CTK_COLOR_THEME)

        super().__init__()
        self._settings = settings
        self._pipeline: TranscriptionPipeline | None = None
        self._processing_thread: threading.Thread | None = None

        self._setup_window()
        self._build_ui()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        logger.info("アプリケーション起動")

    def _setup_window(self) -> None:
        """ウィンドウの基本設定を行う。"""
        self.title(APP_TITLE)
        self.geometry(f"{WINDOW_DEFAULT_WIDTH}x{WINDOW_DEFAULT_HEIGHT}")
        self.minsize(WINDOW_MIN_WIDTH, WINDOW_MIN_HEIGHT)
        self.grid_columnconfigure(0, weight=1)
        # row=0: タイトルバー, row=1: モデル選択, row=2: メインコンテンツ（伸縮）, row=3: フッター
        self.grid_rowconfigure(2, weight=1)

    def _build_ui(self) -> None:
        """全 UI コンポーネントを構築する。"""
        # --- タイトルバー ---
        title_bar = ctk.CTkFrame(self, fg_color="transparent")
        title_bar.grid(row=0, column=0, sticky="ew", padx=16, pady=(12, 0))

        ctk.CTkLabel(
            title_bar,
            text=APP_TITLE,
            font=ctk.CTkFont(size=18, weight="bold"),
        ).pack(side="left")

        ctk.CTkLabel(
            title_bar,
            text=f"出力: {self._settings.output_dir.name}",
            font=ctk.CTkFont(size=11),
            text_color="gray",
        ).pack(side="right")

        # --- モデル選択エリア ---
        self._build_model_selector()

        # --- メインコンテンツエリア ---
        content = ctk.CTkFrame(self, fg_color="transparent")
        content.grid(row=2, column=0, sticky="nsew", padx=16, pady=12)
        content.grid_columnconfigure(0, weight=1)
        content.grid_columnconfigure(1, weight=1)
        content.grid_rowconfigure(0, weight=1)

        # ファイル一覧（左半分）
        self._file_list_panel = FileListPanel(
            content,
            on_files_changed=self._on_files_changed,
        )
        self._file_list_panel.grid(row=0, column=0, sticky="nsew", padx=(0, 8))

        # 進捗パネル（右半分）
        self._progress_panel = ProgressPanel(content)
        self._progress_panel.grid(row=0, column=1, sticky="nsew", padx=(8, 0))

        # --- フッターボタンエリア ---
        footer = ctk.CTkFrame(self, fg_color="transparent")
        footer.grid(row=3, column=0, sticky="ew", padx=16, pady=(0, 12))

        self._start_button = ctk.CTkButton(
            footer,
            text="▶ 文字起こし開始",
            font=ctk.CTkFont(size=13, weight="bold"),
            height=40,
            width=180,
            state="disabled",
            command=self._on_start,
        )
        self._start_button.pack(side="left", padx=4)

        self._cancel_button = ctk.CTkButton(
            footer,
            text="■ キャンセル",
            font=ctk.CTkFont(size=13),
            height=40,
            width=130,
            state="disabled",
            fg_color="#D32F2F",
            hover_color="#B71C1C",
            command=self._on_cancel,
        )
        self._cancel_button.pack(side="left", padx=4)

        self._open_output_button = ctk.CTkButton(
            footer,
            text="📂 出力フォルダを開く",
            font=ctk.CTkFont(size=12),
            height=40,
            width=160,
            fg_color="transparent",
            border_width=1,
            command=self._on_open_output_dir,
        )
        self._open_output_button.pack(side="right", padx=4)

    def _build_model_selector(self) -> None:
        """
        モデル選択ドロップダウンと説明ラベルを構築する。

        WHISPER_MODEL_CHOICES（config/settings.py）を参照するため、
        モデルを追加する際はこのメソッドを変更する必要はない。
        """
        selector_frame = ctk.CTkFrame(self)
        selector_frame.grid(row=1, column=0, sticky="ew", padx=16, pady=(10, 0))
        selector_frame.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(
            selector_frame,
            text="使用モデル:",
            font=ctk.CTkFont(size=13, weight="bold"),
        ).grid(row=0, column=0, padx=(12, 8), pady=10, sticky="w")

        display_names = [choice.display_name for choice in WHISPER_MODEL_CHOICES]
        initial_choice = self._find_choice_by_model_size(self._settings.model_size)

        self._model_var = ctk.StringVar(value=initial_choice.display_name)
        self._model_dropdown = ctk.CTkOptionMenu(
            selector_frame,
            values=display_names,
            variable=self._model_var,
            command=self._on_model_selected,
            width=220,
        )
        self._model_dropdown.grid(row=0, column=1, padx=8, pady=10, sticky="w")

        # 選択中モデルの説明ラベル（要件⑥: モデル選択の説明）
        self._model_description_label = ctk.CTkLabel(
            selector_frame,
            text=initial_choice.description,
            font=ctk.CTkFont(size=11),
            text_color="gray",
            anchor="w",
        )
        self._model_description_label.grid(
            row=0, column=2, padx=(8, 12), pady=10, sticky="ew"
        )
        selector_frame.grid_columnconfigure(2, weight=2)

    @staticmethod
    def _find_choice_by_model_size(model_size: str):  # type: ignore[no-untyped-def]
        """
        model_size 値から対応する ModelChoice を取得する。

        Args:
            model_size: WhisperModelSize の値。

        Returns:
            対応する ModelChoice。見つからない場合は WHISPER_MODEL_CHOICES の先頭。
        """
        for choice in WHISPER_MODEL_CHOICES:
            if choice.model_size == model_size:
                return choice
        return WHISPER_MODEL_CHOICES[0]

    # ------------------------------------------------------------------
    # イベントハンドラ
    # ------------------------------------------------------------------

    def _on_model_selected(self, display_name: str) -> None:
        """
        モデル選択ドロップダウンの選択変更時に呼ばれる。

        説明ラベルの更新のみを行う。実際に AppSettings へ反映するのは
        _on_start() のタイミング（実行単位での値渡し）であり、
        ここではグローバルな状態を書き換えない。

        Args:
            display_name: 選択された表示名。
        """
        choice = get_model_choice_by_display_name(display_name)
        self._model_description_label.configure(text=choice.description)
        logger.debug("モデル選択変更: %s", choice.model_size)

    def _on_files_changed(self, file_paths: list[Path]) -> None:
        """
        ファイルリスト変更時に呼ばれる。開始ボタンの有効/無効を切替える。

        Args:
            file_paths: 現在のファイルパスリスト。
        """
        has_files = len(file_paths) > 0
        is_idle = self._processing_thread is None or not self._processing_thread.is_alive()
        state = "normal" if (has_files and is_idle) else "disabled"
        self._start_button.configure(state=state)

    def _on_start(self) -> None:
        """文字起こし処理を開始する。"""
        file_paths = self._file_list_panel.get_file_paths()
        if not file_paths:
            return

        # GUI で選択中のモデルを反映した実行単位の設定を生成する。
        # self._settings 自体は書き換えず、replace() でコピーを作ることで
        # 「実行ごとに独立した設定」を Pipeline に渡すグローバル非依存の構造にする。
        selected_choice = get_model_choice_by_display_name(self._model_var.get())
        run_settings = replace(self._settings, model_size=selected_choice.model_size)
        logger.info(
            "文字起こし開始: model=%s, device=%s",
            run_settings.model_size,
            run_settings.resolve_device(),
        )

        self._set_processing_mode(True)
        self._progress_panel.reset()
        self._progress_panel.on_processing_start(len(file_paths))

        callbacks = PipelineCallbacks(
            on_status=self._safe_callback(self._progress_panel.update_status),
            on_file_start=self._safe_callback(self._on_pipeline_file_start),
            on_file_complete=self._safe_callback(self._on_pipeline_file_complete),
            on_file_error=self._safe_callback(self._on_pipeline_file_error),
            on_all_complete=self._safe_callback(self._on_pipeline_all_complete),
            on_progress=self._safe_callback(self._progress_panel.update_progress),
            on_phase_change=self._safe_callback(self._progress_panel.update_phase),
            on_eta_update=self._safe_callback(self._progress_panel.update_eta),
        )

        self._pipeline = TranscriptionPipeline(run_settings, callbacks)
        self._processing_thread = threading.Thread(
            target=self._pipeline.run,
            args=(file_paths,),
            daemon=True,
        )
        self._processing_thread.start()
        logger.info("処理スレッドを開始しました")

    def _on_cancel(self) -> None:
        """処理のキャンセルを要求する。"""
        if self._pipeline is not None:
            self._pipeline.cancel()
            self._progress_panel.update_status("キャンセル中...")
            self._cancel_button.configure(state="disabled")
            logger.info("ユーザーがキャンセルを要求しました")

    def _on_open_output_dir(self) -> None:
        """出力フォルダをOSのファイルマネージャで開く。"""
        import subprocess
        import sys

        output_dir = self._settings.output_dir
        output_dir.mkdir(parents=True, exist_ok=True)

        try:
            if sys.platform == "win32":
                subprocess.Popen(["explorer", str(output_dir)])
            elif sys.platform == "darwin":
                subprocess.Popen(["open", str(output_dir)])
            else:
                subprocess.Popen(["xdg-open", str(output_dir)])
        except Exception as exc:
            logger.warning("出力フォルダを開けませんでした: %s", exc)

    def _on_close(self) -> None:
        """ウィンドウ終了処理。処理中の場合は確認ダイアログを表示する。"""
        is_running = (
            self._processing_thread is not None
            and self._processing_thread.is_alive()
        )
        if is_running:
            confirmed = messagebox.askyesno(
                "確認",
                "処理中です。終了しますか？\n（処理中のファイルはキャンセルされます）",
            )
            if not confirmed:
                return
            if self._pipeline:
                self._pipeline.cancel()

        logger.info("アプリケーション終了")
        self.destroy()

    # ------------------------------------------------------------------
    # Pipeline コールバックのブリッジ（スレッドセーフ）
    # ------------------------------------------------------------------

    def _safe_callback(self, func):  # type: ignore[no-untyped-def]
        """
        バックグラウンドスレッドから GUI スレッドへ安全に呼び出すラッパーを返す。

        Args:
            func: GUI スレッドで実行したい関数。

        Returns:
            after() でスケジュールするラッパー関数。
        """
        def wrapper(*args, **kwargs):  # type: ignore[no-untyped-def]
            self.after(0, lambda: func(*args, **kwargs))
        return wrapper

    def _on_pipeline_file_start(
        self, file_path: Path, index: int, total: int
    ) -> None:
        """
        パイプラインからファイル処理開始通知を受けたときの処理。

        Args:
            file_path: 処理開始したファイルパス。
            index: 現在のインデックス（1始まり）。
            total: 全ファイル数。
        """
        self._progress_panel.update_current_file(file_path, index, total)

    def _on_pipeline_file_complete(self, result: FileProcessingResult) -> None:
        """
        パイプラインからファイル処理完了通知を受けたときの処理。

        Args:
            result: 完了した処理結果。
        """
        self._progress_panel.append_log(
            f"✓ 完了: {result.source_path.name} → {result.output_path}"
            f" ({result.elapsed_seconds:.1f}秒)"
        )
        if result.warning_message:
            self._progress_panel.append_log(f"⚠ 注意: {result.warning_message}")

    def _on_pipeline_file_error(self, result: FileProcessingResult) -> None:
        """
        パイプラインからファイル処理エラー通知を受けたときの処理。

        Args:
            result: エラーとなった処理結果。
        """
        self._progress_panel.append_log(
            f"✗ エラー: {result.source_path.name} — {result.error_message}"
        )
        self._progress_panel.update_status(
            f"エラー: {result.source_path.name}"
        )

    def _on_pipeline_all_complete(
        self, results: list[FileProcessingResult]
    ) -> None:
        """
        全ファイル処理完了通知を受けたときの処理。

        Args:
            results: 全ファイルの処理結果リスト。
        """
        self._progress_panel.on_processing_end()
        self._set_processing_mode(False)

        success_count = sum(1 for r in results if r.success)
        error_count = len(results) - success_count

        summary = f"完了: {success_count} 件成功"
        if error_count > 0:
            summary += f"、{error_count} 件失敗"

        self._progress_panel.append_log(summary)

        # 完了通知ダイアログ
        if error_count == 0:
            messagebox.showinfo(
                "処理完了",
                f"{success_count} 件の文字起こしが完了しました。\n"
                f"出力先: {self._settings.output_dir}",
            )
        else:
            messagebox.showwarning(
                "処理完了（一部エラー）",
                f"成功: {success_count} 件\nエラー: {error_count} 件\n"
                f"詳細はログエリアを確認してください。",
            )

        logger.info("全処理完了: 成功=%d, エラー=%d", success_count, error_count)

    # ------------------------------------------------------------------
    # 処理モード切替
    # ------------------------------------------------------------------

    def _set_processing_mode(self, is_processing: bool) -> None:
        """
        処理中・待機中に応じてUI状態を切替える。

        Args:
            is_processing: True で処理中モード、False で待機中モード。
        """
        self._start_button.configure(
            state="disabled" if is_processing else "normal"
        )
        self._cancel_button.configure(
            state="normal" if is_processing else "disabled"
        )
        self._file_list_panel.set_enabled(not is_processing)
        self._model_dropdown.configure(
            state="disabled" if is_processing else "normal"
        )