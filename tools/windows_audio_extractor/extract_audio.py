#!/usr/bin/env python3
"""
動画から音声ファイル（WAV / mono / 16kHz / PCM）を GUI で選択して一括抽出する。

出力先:
    このスクリプトと同じフォルダ内の audio/

使い方:
    1. 本スクリプトを実行する。
    2. 「動画ファイルを追加」または「フォルダを追加」で入力を選択する。
    3. 「音声抽出を開始」を押す。
"""

from __future__ import annotations

import os
import queue
import shutil
import subprocess
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

SCRIPT_DIR = Path(__file__).resolve().parent
DEFAULT_OUTPUT_DIR = SCRIPT_DIR / "audio"

VIDEO_EXTENSIONS = frozenset({
    ".mp4",
    ".mov",
    ".mkv",
    ".avi",
    ".webm",
    ".m4v",
    ".wmv",
    ".flv",
    ".mpg",
    ".mpeg",
    ".ts",
})


# ==================================================
# 高解像度（DPI）対応
# ==================================================
def enable_high_dpi_support() -> None:
    """
    Windows 向けに DPI 対応を有効化する。
    Tkinter を高解像度ディスプレイでぼやけにくくするための設定。
    """
    if sys.platform != "win32":
        return

    try:
        import ctypes

        try:
            # Per-Monitor DPI Aware
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            # System DPI Aware
            ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


def configure_dpi_scaling(root: tk.Tk) -> None:
    """
    画面 DPI に基づいて Tk のスケーリングを調整する。
    環境によっては効果がない場合もあるため、失敗しても無視する。
    """
    try:
        scaling = root.winfo_fpixels("1i") / 72.0
        root.tk.call("tk", "scaling", scaling)
    except Exception:
        pass


# ==================================================
# 共通ユーティリティ
# ==================================================
def _unlink_if_exists(path: Path) -> None:
    """
    ファイルが存在すれば削除する。
    """
    try:
        path.unlink()
    except FileNotFoundError:
        pass


def find_ffmpeg() -> Path:
    """
    FFmpeg 実行ファイルを探す。

    優先順位:
        1. 環境変数 FFMPEG_EXE
        2. このスクリプトと同じフォルダ内のローカル配置
        3. PATH
    """
    candidates: list[Path] = []

    env_ffmpeg = os.environ.get("FFMPEG_EXE")
    if env_ffmpeg:
        candidates.append(Path(env_ffmpeg))

    candidates.extend([
        SCRIPT_DIR / "ffmpeg" / "bin" / "ffmpeg.exe",
        SCRIPT_DIR / "bin" / "ffmpeg.exe",
        SCRIPT_DIR / "ffmpeg.exe",
    ])

    for candidate in candidates:
        if candidate.is_file():
            return candidate

    found = shutil.which("ffmpeg")
    if found:
        return Path(found)

    raise FileNotFoundError(
        "FFmpeg が見つかりません。\n"
        "以下のいずれかを実施してください。\n"
        "1. FFmpeg をインストールして PATH に追加する。\n"
        "2. このフォルダの下に ffmpeg\\bin\\ffmpeg.exe を配置する。\n"
        "3. 環境変数 FFMPEG_EXE に ffmpeg.exe のフルパスを設定する。"
    )


def validate_ffmpeg(ffmpeg_path: Path) -> None:
    """
    FFmpeg が実行可能か確認する。
    """
    try:
        result = subprocess.run(
            [str(ffmpeg_path), "-version"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
        )
    except OSError as exc:
        raise RuntimeError(f"FFmpeg を実行できません: {ffmpeg_path}") from exc

    if result.returncode != 0:
        stderr_text = result.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"FFmpeg のバージョン確認に失敗しました: {stderr_text}")


def collect_video_files_from_folder(folder: Path) -> list[Path]:
    """
    フォルダ内から動画ファイルを再帰的に収集する。
    """
    if not folder.is_dir():
        return []

    return sorted(
        path for path in folder.rglob("*")
        if path.is_file() and path.suffix.lower() in VIDEO_EXTENSIONS
    )


def extract_audio(
    video_path: Path,
    output_path: Path,
    ffmpeg_path: Path,
    overwrite: bool,
) -> str:
    """
    1件の動画から音声を抽出する。

    Returns:
        "success" : 抽出成功
        "skipped" : 既存ファイルがあり、上書きしないためスキップ
    """
    if not video_path.exists():
        raise FileNotFoundError(f"動画ファイルが見つかりません: {video_path}")

    if output_path.is_dir():
        raise RuntimeError(f"出力先がファイルではなくディレクトリです: {output_path}")

    if output_path.exists() and not overwrite:
        return "skipped"

    command = [
        str(ffmpeg_path),
        "-hide_banner",
        "-loglevel", "error",
        "-y",
        "-i", str(video_path),
        "-vn",
        "-acodec", "pcm_s16le",
        "-ar", "16000",
        "-ac", "1",
        str(output_path),
    ]

    result = subprocess.run(
        command,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )

    if result.returncode != 0:
        _unlink_if_exists(output_path)
        stderr_text = result.stderr.decode("utf-8", errors="replace").strip()
        detail = stderr_text[-1500:] if stderr_text else "FFmpeg がエラーを返しました。"
        raise RuntimeError(detail)

    if not output_path.exists() or output_path.stat().st_size == 0:
        _unlink_if_exists(output_path)
        raise RuntimeError(
            "出力ファイルが生成されませんでした。"
            "動画に音声ストリームがない可能性があります。"
        )

    return "success"


# ==================================================
# GUI 本体
# ==================================================
class AudioExtractorApp:
    """
    動画 → 音声抽出 GUI。
    """

    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("動画 → 音声抽出ツール")
        self.root.geometry("980x720")
        self.root.minsize(860, 600)

        self.output_dir = DEFAULT_OUTPUT_DIR
        self.selected_paths: list[Path] = []

        self.overwrite_var = tk.BooleanVar(value=False)
        self.processing = False

        self.log_queue: queue.Queue = queue.Queue()

        self._build_ui()

        self._append_log("音声抽出ツールを起動しました。")
        self._append_log(f"出力先: {self.output_dir}")
        self._append_log("「動画ファイルを追加」または「フォルダを追加」から入力を選択してください。")

        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self._poll_queue()

    # --------------------------------------------------
    # UI 構築
    # --------------------------------------------------
    def _build_ui(self) -> None:
        style = ttk.Style(self.root)

        if sys.platform == "win32":
            try:
                style.theme_use("vista")
            except Exception:
                pass

        main_frame = ttk.Frame(self.root, padding=12)
        main_frame.pack(fill=tk.BOTH, expand=True)

        # --- 出力先 ---
        output_frame = ttk.LabelFrame(main_frame, text="出力先", padding=8)
        output_frame.pack(fill=tk.X)

        output_var = tk.StringVar(value=str(self.output_dir))
        output_entry = ttk.Entry(output_frame, textvariable=output_var, state="readonly")
        output_entry.pack(fill=tk.X)

        # --- 入力選択ボタン ---
        button_frame = ttk.Frame(main_frame)
        button_frame.pack(fill=tk.X, pady=(10, 0))

        self.add_files_button = ttk.Button(
            button_frame,
            text="動画ファイルを追加...",
            command=self._add_files,
        )
        self.add_files_button.pack(side=tk.LEFT, padx=(0, 6))

        self.add_folder_button = ttk.Button(
            button_frame,
            text="フォルダを追加...",
            command=self._add_folder,
        )
        self.add_folder_button.pack(side=tk.LEFT, padx=(0, 6))

        self.remove_button = ttk.Button(
            button_frame,
            text="選択項目を削除",
            command=self._remove_selected,
        )
        self.remove_button.pack(side=tk.LEFT, padx=(0, 6))

        self.clear_button = ttk.Button(
            button_frame,
            text="クリア",
            command=self._clear_files,
        )
        self.clear_button.pack(side=tk.RIGHT)

        # --- ファイル一覧 ---
        list_frame = ttk.LabelFrame(main_frame, text="入力ファイル", padding=8)
        list_frame.pack(fill=tk.BOTH, expand=True, pady=(10, 0))

        list_inner = ttk.Frame(list_frame)
        list_inner.pack(fill=tk.BOTH, expand=True)

        scrollbar = ttk.Scrollbar(list_inner, orient=tk.VERTICAL)
        self.file_listbox = tk.Listbox(
            list_inner,
            selectmode=tk.EXTENDED,
            yscrollcommand=scrollbar.set,
            font=("Yu Gothic UI", 9),
        )
        scrollbar.config(command=self.file_listbox.yview)

        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        self.file_listbox.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        self.count_label = ttk.Label(main_frame, text="0 件選択中")
        self.count_label.pack(anchor=tk.W, pady=(4, 0))

        # --- オプション ---
        option_frame = ttk.Frame(main_frame)
        option_frame.pack(fill=tk.X, pady=(8, 0))

        self.overwrite_checkbutton = ttk.Checkbutton(
            option_frame,
            text="既存の音声ファイルを上書きする",
            variable=self.overwrite_var,
        )
        self.overwrite_checkbutton.pack(anchor=tk.W)

        # --- ログ ---
        log_frame = ttk.LabelFrame(main_frame, text="ログ", padding=8)
        log_frame.pack(fill=tk.BOTH, expand=True, pady=(10, 0))

        self.log_text = tk.Text(
            log_frame,
            height=10,
            state="disabled",
            wrap="none",
            font=("Consolas", 9),
        )
        self.log_text.pack(fill=tk.BOTH, expand=True)

        # --- 実行ボタン ---
        footer_frame = ttk.Frame(main_frame)
        footer_frame.pack(fill=tk.X, pady=(10, 0))

        self.start_button = ttk.Button(
            footer_frame,
            text="音声抽出を開始",
            command=self._start,
            state="disabled",
        )
        self.start_button.pack(side=tk.LEFT)

        self.close_button = ttk.Button(
            footer_frame,
            text="終了",
            command=self.root.destroy,
        )
        self.close_button.pack(side=tk.RIGHT)

        self._refresh_buttons()

    # --------------------------------------------------
    # UI 更新
    # --------------------------------------------------
    def _refresh_listbox(self) -> None:
        self.file_listbox.delete(0, tk.END)

        for index, path in enumerate(self.selected_paths, start=1):
            self.file_listbox.insert(
                tk.END,
                f"{index:>3}. {path.name}    [{path.parent}]",
            )

        self.count_label.config(text=f"{len(self.selected_paths)} 件選択中")

    def _refresh_buttons(self) -> None:
        state = "disabled" if self.processing else "normal"

        self.add_files_button.config(state=state)
        self.add_folder_button.config(state=state)
        self.remove_button.config(state=state)
        self.clear_button.config(state=state)
        self.overwrite_checkbutton.config(state=state)
        self.close_button.config(state=state)

        if self.processing:
            self.start_button.config(state="disabled")
        else:
            self.start_button.config(
                state="normal" if self.selected_paths else "disabled"
            )

    def _append_log(self, message: str) -> None:
        self.log_text.configure(state="normal")
        self.log_text.insert(tk.END, message + "\n")
        self.log_text.see(tk.END)
        self.log_text.configure(state="disabled")

    def _queue_log(self, message: str) -> None:
        self.log_queue.put(("log", message))

    # --------------------------------------------------
    # 入力選択
    # --------------------------------------------------
    def _add_files(self) -> None:
        video_pattern = " ".join(f"*{ext}" for ext in sorted(VIDEO_EXTENSIONS))

        selected = filedialog.askopenfilenames(
            title="動画ファイルを選択",
            filetypes=[
                ("動画ファイル", video_pattern),
                ("すべてのファイル", "*.*"),
            ],
        )

        if selected:
            self._add_paths([Path(path) for path in selected])

    def _add_folder(self) -> None:
        selected = filedialog.askdirectory(
            title="動画フォルダを選択",
        )

        if selected:
            folder = Path(selected)
            self._add_paths(collect_video_files_from_folder(folder))

    def _add_paths(self, paths: list[Path]) -> None:
        added = 0
        skipped_unsupported = 0
        skipped_duplicate = 0

        existing = set(self.selected_paths)

        for raw_path in paths:
            path = raw_path.resolve()

            if path in existing:
                skipped_duplicate += 1
                continue

            if path.suffix.lower() not in VIDEO_EXTENSIONS:
                skipped_unsupported += 1
                continue

            self.selected_paths.append(path)
            existing.add(path)
            added += 1

        if added > 0:
            self._append_log(f"{added} 件を追加しました。")

        if skipped_duplicate > 0:
            self._append_log(f"{skipped_duplicate} 件は既に追加済みのためスキップしました。")

        if skipped_unsupported > 0:
            self._append_log(
                f"{skipped_unsupported} 件は動画拡張子ではないためスキップしました。"
            )

        self._refresh_listbox()
        self._refresh_buttons()

    def _remove_selected(self) -> None:
        selected_indices = list(self.file_listbox.curselection())

        if not selected_indices:
            return

        for index in reversed(selected_indices):
            del self.selected_paths[index]

        self._append_log("選択項目を削除しました。")
        self._refresh_listbox()
        self._refresh_buttons()

    def _clear_files(self) -> None:
        self.selected_paths.clear()
        self._append_log("入力リストをクリアしました。")
        self._refresh_listbox()
        self._refresh_buttons()

    # --------------------------------------------------
    # 処理実行
    # --------------------------------------------------
    def _start(self) -> None:
        if not self.selected_paths:
            return

        try:
            self.output_dir.mkdir(parents=True, exist_ok=True)
        except Exception as exc:
            messagebox.showerror("エラー", f"出力先フォルダを作成できません。\n{exc}")
            return

        self._append_log("処理を開始します。")

        self.processing = True
        self._refresh_buttons()

        worker = threading.Thread(
            target=self._run_worker,
            args=(
                self.overwrite_var.get(),
                list(self.selected_paths),
            ),
            daemon=True,
        )
        worker.start()

    def _run_worker(
        self,
        overwrite: bool,
        paths: list[Path],
    ) -> None:
        try:
            ffmpeg_path = find_ffmpeg()
            validate_ffmpeg(ffmpeg_path)
            self._queue_log(f"FFmpeg: {ffmpeg_path}")
        except Exception as exc:
            self.log_queue.put(("fatal", str(exc)))
            return

        success_count = 0
        failure_count = 0
        skip_count = 0
        total = len(paths)

        self._queue_log(f"対象ファイル数: {total}")
        self._queue_log("")

        for index, video_path in enumerate(paths, start=1):
            output_path = self.output_dir / f"{video_path.stem}.wav"

            self._queue_log(f"[{index}/{total}] {video_path.name}")

            try:
                status = extract_audio(
                    video_path=video_path,
                    output_path=output_path,
                    ffmpeg_path=ffmpeg_path,
                    overwrite=overwrite,
                )

                if status == "success":
                    success_count += 1
                    self._queue_log(f"  成功: {output_path}")
                else:
                    skip_count += 1
                    self._queue_log(
                        "  スキップ: 既存の音声ファイルがあります。"
                        "上書きする場合はチェックを入れてください。"
                    )

            except Exception as exc:
                failure_count += 1
                self._queue_log(f"  失敗: {exc}")

            self._queue_log("")

        self.log_queue.put(("done", success_count, failure_count, skip_count))

    def _poll_queue(self) -> None:
        try:
            while True:
                item = self.log_queue.get_nowait()
                kind = item[0]

                if kind == "log":
                    message = item[1]
                    self._append_log(message)

                elif kind == "fatal":
                    message = item[1]
                    self._append_log(f"[エラー] {message}")
                    self.processing = False
                    self._refresh_buttons()
                    messagebox.showerror("エラー", message)

                elif kind == "done":
                    success_count = item[1]
                    failure_count = item[2]
                    skip_count = item[3]

                    summary = (
                        "処理完了\n"
                        f"成功: {success_count} 件\n"
                        f"失敗: {failure_count} 件\n"
                        f"スキップ: {skip_count} 件"
                    )

                    self._append_log("=" * 40)
                    self._append_log(f"成功: {success_count} 件")
                    self._append_log(f"失敗: {failure_count} 件")
                    self._append_log(f"スキップ: {skip_count} 件")
                    self._append_log("=" * 40)

                    self.processing = False
                    self._refresh_buttons()

                    if failure_count > 0:
                        messagebox.showwarning("処理完了（一部エラー）", summary)
                    else:
                        messagebox.showinfo("処理完了", summary)

        except queue.Empty:
            pass

        self.root.after(100, self._poll_queue)

    def _on_close(self) -> None:
        if self.processing:
            confirmed = messagebox.askyesno(
                "確認",
                "処理中です。\n終了しますか？",
            )
            if not confirmed:
                return

        self.root.destroy()


# ==================================================
# エントリーポイント
# ==================================================
def main() -> None:
    enable_high_dpi_support()

    root = tk.Tk()
    configure_dpi_scaling(root)

    app = AudioExtractorApp(root)  # noqa: F841

    root.mainloop()


if __name__ == "__main__":
    main()