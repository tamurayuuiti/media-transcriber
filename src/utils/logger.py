"""
ロギング設定モジュール。

アプリケーション全体で共有するロガーをここで初期化する。
ファイルログ + コンソールログの両方を出力する。
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path

from config.settings import LOG_FILE_NAME

#: アプリケーションルートロガー名
APP_LOGGER_NAME: str = "whisper_transcriber"

#: ログフォーマット
LOG_FORMAT: str = "%(asctime)s [%(levelname)s] %(name)s - %(message)s"
LOG_DATE_FORMAT: str = "%Y-%m-%d %H:%M:%S"


def setup_logger(log_dir: Path | None = None) -> logging.Logger:
    """
    アプリケーションロガーをセットアップして返す。

    既にハンドラが設定されている場合は再設定しない（多重呼び出し対策）。

    Args:
        log_dir: ログファイルを保存するディレクトリ。
                 None の場合はファイルへの出力を行わない。

    Returns:
        設定済みの Logger インスタンス。
    """
    logger = logging.getLogger(APP_LOGGER_NAME)
    # Colab などルートロガーにもハンドラがある環境で、同じログが二重に出るのを防ぐ
    logger.propagate = False

    if logger.handlers:
        return logger

    logger.setLevel(logging.DEBUG)
    formatter = logging.Formatter(fmt=LOG_FORMAT, datefmt=LOG_DATE_FORMAT)

    # コンソールハンドラ（INFO 以上）
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(logging.INFO)
    console_handler.setFormatter(formatter)
    logger.addHandler(console_handler)

    # ファイルハンドラ（DEBUG 以上）
    if log_dir is not None:
        log_dir.mkdir(parents=True, exist_ok=True)
        log_path = log_dir / LOG_FILE_NAME
        file_handler = logging.FileHandler(log_path, encoding="utf-8")
        file_handler.setLevel(logging.DEBUG)
        file_handler.setFormatter(formatter)
        logger.addHandler(file_handler)

    return logger


def get_logger(name: str = "") -> logging.Logger:
    """
    モジュール用の子ロガーを返す。

    Args:
        name: モジュール識別子（例: "core.transcriber"）。

    Returns:
        子ロガーインスタンス。
    """
    child_name = f"{APP_LOGGER_NAME}.{name}" if name else APP_LOGGER_NAME
    return logging.getLogger(child_name)