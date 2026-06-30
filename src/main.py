"""
アプリケーションエントリーポイント。

ロガーをセットアップし、設定を初期化してアプリケーションを起動する。
"""

from __future__ import annotations

import sys
from pathlib import Path

# プロジェクトルートを sys.path に追加（パッケージ未インストール環境対応）
_PROJECT_ROOT = Path(__file__).resolve().parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from config.settings import AppSettings
from gui.app import App
from utils.logger import setup_logger


def main() -> None:
    """アプリケーションのエントリーポイント。"""
    settings = AppSettings()

    # ログディレクトリは出力ディレクトリと同じ場所に配置
    setup_logger(log_dir=settings.output_dir)

    from utils.logger import get_logger
    logger = get_logger()
    logger.info("=== Whisper 文字起こしツール 起動 ===")
    logger.info("設定: model=%s, device=%s, output=%s",
                settings.model_size, settings.device, settings.output_dir)

    try:
        app = App(settings)
        app.mainloop()
    except Exception:
        logger.exception("予期しないエラーが発生しました")
        sys.exit(1)
    finally:
        logger.info("=== アプリケーション終了 ===")


if __name__ == "__main__":
    main()