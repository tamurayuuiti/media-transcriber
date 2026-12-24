"""
ファイル一覧パネルモジュール。

選択されたファイルのリスト表示・追加・削除・クリアを担当する。
ドラッグ&ドロップにも対応する。
"""

from __future__ import annotations

from pathlib import Path
from tkinter import filedialog
from typing import Callable

import customtkinter as ctk

from config.settings import FILE_DIALOG_FILETYPES, SUPPORTED_EXTENSIONS
from utils.logger import get_logger

logger = get_logger("gui.file_list_panel")


class FileListPanel(ctk.CTkFrame):
    """
    ファイル選択・一覧表示パネル。

    ファイルの追加・削除・クリアを行い、
    変更があるたびに on_files_changed コールバックを呼ぶ。

    Attributes:
        _file_paths: 現在選択されているファイルパスリスト。
        _on_files_changed: ファイルリスト変更時コールバック。
    """

    def __init__(
        self,
        master: ctk.CTk | ctk.CTkFrame,
        on_files_changed: Callable[[list[Path]], None],
        **kwargs,
    ) -> None:
        """
        FileListPanel を初期化する。

        Args:
            master: 親ウィジェット。
            on_files_changed: ファイルリスト変更時に呼ばれるコールバック。
            **kwargs: CTkFrame に渡す追加引数。
        """
        super().__init__(master, **kwargs)
        self._file_paths: list[Path] = []
        self._on_files_changed = on_files_changed
        self._build_ui()

    def _build_ui(self) -> None:
        """UI コンポーネントを構築する。"""
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        # ヘッダ行
        header_frame = ctk.CTkFrame(self, fg_color="transparent")
        header_frame.grid(row=0, column=0, sticky="ew", padx=8, pady=(8, 4))
        header_frame.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            header_frame,
            text="処理ファイル",
            font=ctk.CTkFont(size=13, weight="bold"),
        ).grid(row=0, column=0, sticky="w")

        btn_frame = ctk.CTkFrame(header_frame, fg_color="transparent")
        btn_frame.grid(row=0, column=1, sticky="e")

        ctk.CTkButton(
            btn_frame,
            text="＋ファイルを追加",
            width=120,
            height=28,
            command=self._on_add_files,
        ).pack(side="left", padx=4)

        ctk.CTkButton(
            btn_frame,
            text="クリア",
            width=70,
            height=28,
            fg_color="transparent",
            border_width=1,
            command=self._on_clear,
        ).pack(side="left", padx=4)

        # ファイルリスト
        list_frame = ctk.CTkFrame(self)
        list_frame.grid(row=1, column=0, sticky="nsew", padx=8, pady=(0, 8))
        list_frame.grid_columnconfigure(0, weight=1)
        list_frame.grid_rowconfigure(0, weight=1)

        self._listbox = ctk.CTkTextbox(
            list_frame,
            state="disabled",
            font=ctk.CTkFont(size=12),
            wrap="none",
        )
        self._listbox.grid(row=0, column=0, sticky="nsew", padx=4, pady=4)

        # ドロップゾーンラベル（ファイルがない時のヒント）
        self._drop_hint = ctk.CTkLabel(
            list_frame,
            text="ここにファイルをドロップするか\n「ファイルを追加」ボタンを押してください\n\n対応形式: mp3 wav m4a flac aac ogg\n         mp4 mov mkv avi webm\n         pptx ppsx",
            font=ctk.CTkFont(size=12),
            text_color="gray",
        )
        self._drop_hint.grid(row=0, column=0)

        # ドラッグ&ドロップ設定（tkinterdnd2 がある場合のみ有効化）
        self._setup_drag_and_drop()

        # ステータスラベル（件数表示）
        self._count_label = ctk.CTkLabel(
            self,
            text="0 件選択中",
            font=ctk.CTkFont(size=11),
            text_color="gray",
        )
        self._count_label.grid(row=2, column=0, sticky="w", padx=12, pady=(0, 6))

    def _setup_drag_and_drop(self) -> None:
        """
        tkinterdnd2 が利用可能な場合にドラッグ&ドロップを設定する。

        ライブラリがない場合は警告のみ表示してスキップする。
        """
        try:
            self._listbox.drop_target_register("DND_Files")  # type: ignore[attr-defined]
            self._listbox.dnd_bind(  # type: ignore[attr-defined]
                "<<Drop>>", self._on_drop
            )
            logger.debug("ドラッグ&ドロップを有効化しました")
        except AttributeError:
            logger.debug("tkinterdnd2 が利用できないためドラッグ&ドロップは無効です")

    def _on_drop(self, event) -> None:  # type: ignore[no-untyped-def]
        """
        ドラッグ&ドロップイベントを処理する。

        Args:
            event: ドロップイベント（data 属性にパス文字列が入る）。
        """
        raw = event.data
        # tkinterdnd2 はスペースを {} で囲んで返す場合がある
        paths = self._parse_drop_paths(raw)
        self._add_paths(paths)

    def _parse_drop_paths(self, raw: str) -> list[Path]:
        """
        ドロップイベントの raw データをパスリストに変換する。

        Args:
            raw: ドロップイベントの data 文字列。

        Returns:
            パスリスト。
        """
        import re
        # {パス} 形式と スペース区切り の両方に対応
        paths: list[Path] = []
        tokens = re.findall(r"\{([^}]+)\}|(\S+)", raw)
        for braced, plain in tokens:
            token = braced or plain
            if token:
                paths.append(Path(token))
        return paths

    def _on_add_files(self) -> None:
        """ファイル選択ダイアログを開いてファイルを追加する。"""
        from config.settings import DEFAULT_INPUT_DIR

        initial_dir = str(DEFAULT_INPUT_DIR) if DEFAULT_INPUT_DIR.exists() else None

        file_strings = filedialog.askopenfilenames(
            title="音声・動画・スライドファイルを選択",
            filetypes=FILE_DIALOG_FILETYPES,
            initialdir=initial_dir,
        )
        paths = [Path(p) for p in file_strings]
        self._add_paths(paths)

    def _on_clear(self) -> None:
        """選択ファイルをすべてクリアする。"""
        self._file_paths.clear()
        self._refresh_display()
        self._on_files_changed([])
        logger.debug("ファイルリストをクリアしました")

    def _add_paths(self, paths: list[Path]) -> None:
        """
        パスリストを検証してファイルリストに追加する。

        重複・非対応形式は除外する。

        Args:
            paths: 追加するパスリスト。
        """
        added = 0
        for path in paths:
            if path in self._file_paths:
                logger.debug("重複スキップ: %s", path.name)
                continue
            if path.suffix.lower() not in SUPPORTED_EXTENSIONS:
                logger.warning("非対応形式スキップ: %s", path.name)
                continue
            self._file_paths.append(path)
            added += 1

        if added > 0:
            self._refresh_display()
            self._on_files_changed(list(self._file_paths))
            logger.debug("%d ファイルを追加しました", added)

    def _refresh_display(self) -> None:
        """リストボックスの表示を現在のファイルリストで更新する。"""
        self._listbox.configure(state="normal")
        self._listbox.delete("1.0", "end")

        if self._file_paths:
            self._drop_hint.grid_remove()
            for i, path in enumerate(self._file_paths, start=1):
                self._listbox.insert("end", f"{i:>3}. {path.name}\n")
                self._listbox.insert("end", f"       {path.parent}\n\n")
        else:
            self._drop_hint.grid()

        self._listbox.configure(state="disabled")
        self._count_label.configure(text=f"{len(self._file_paths)} 件選択中")

    def get_file_paths(self) -> list[Path]:
        """
        現在選択されているファイルパスリストを返す。

        Returns:
            ファイルパスのコピーリスト。
        """
        return list(self._file_paths)

    def set_enabled(self, enabled: bool) -> None:
        """
        パネルの操作可否を設定する（処理中は無効化する）。

        Args:
            enabled: True で有効、False で無効。
        """
        state: str = "normal" if enabled else "disabled"
        for widget in self.winfo_children():
            try:
                widget.configure(state=state)  # type: ignore[call-arg]
            except Exception:
                pass