"""
ログ出力のテスト。

実行方法: python -m unittest discover -s tests
"""

from __future__ import annotations

import io
import logging
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from config.settings import AppSettings
from core.transcriber import WhisperTranscriber
from utils.logger import APP_LOGGER_NAME, get_logger, setup_logger


class LoggingTest(unittest.TestCase):
    def setUp(self) -> None:
        app_logger = logging.getLogger(APP_LOGGER_NAME)
        state = (app_logger.handlers[:], app_logger.level, app_logger.propagate)

        def restore() -> None:
            app_logger.handlers[:], app_logger.propagate = state[0], state[2]
            app_logger.setLevel(state[1])

        self.addCleanup(restore)
        app_logger.handlers.clear()

    def test_message_is_not_repeated_by_root_handler(self) -> None:
        output = io.StringIO()
        root_handler = logging.StreamHandler(output)
        logging.getLogger().addHandler(root_handler)
        self.addCleanup(logging.getLogger().removeHandler, root_handler)

        with redirect_stdout(output):
            setup_logger()
            get_logger("test").info("一度だけ")

        self.assertEqual(output.getvalue().count("一度だけ"), 1)

    def test_library_error_is_reported_as_is(self) -> None:
        transcriber = WhisperTranscriber(AppSettings(device="cpu"))
        transcriber._model = mock.Mock()
        transcriber._model.transcribe.side_effect = TypeError("metadata_errors")

        with self.assertRaisesRegex(TypeError, "metadata_errors"):
            transcriber.transcribe(Path(__file__))
        transcriber._model.transcribe.assert_called_once()


if __name__ == "__main__":
    unittest.main()
