import json
import tempfile
import unittest
from contextlib import chdir, redirect_stderr
from io import StringIO
from pathlib import Path

from moss_live_client.config import load_config
from moss_live_client.logger import configure_logging, logger


class ConfigTests(unittest.TestCase):
    def test_defaults_and_invalid_values(self):
        with tempfile.TemporaryDirectory() as folder, chdir(folder):
            path = Path("config.local.json")
            with self.assertRaises(ValueError):
                load_config()
            path.write_text('{"moss":{"api_key":"secret"}}')
            config = load_config()
            self.assertNotIn("secret", repr(config))
            self.assertEqual(config.moss.idle_timeout_s, 30)
            self.assertFalse(config.video.enabled)
            for bad in (
                {"moss": {"idle_timeout_s": 4}},
                {"video": {"fps": 31}},
                {"audio": {"speaker": False}},
                {"moss": {"speed": 2}},
            ):
                bad.setdefault("moss", {})["api_key"] = "secret"
                path.write_text(json.dumps(bad))
                with self.assertRaises(ValueError):
                    load_config()

    def test_logging(self):
        terminal = StringIO()
        with tempfile.TemporaryDirectory() as folder, chdir(folder), redirect_stderr(terminal):
            for _ in range(2):
                configure_logging("secret")
                logger.info("普通 secret")
                logger.bind(file_only=True).debug("仅文件")
                try:
                    raise RuntimeError("secret")
                except RuntimeError:
                    logger.exception("错误", file_only=True)
                logger.remove()
            contents = next(Path("logs").glob("*.log")).read_text()
            self.assertEqual(contents.count("仅文件"), 2)
            self.assertNotIn("仅文件", terminal.getvalue())
            self.assertEqual(terminal.getvalue().count("普通"), 2)
            self.assertIn("RuntimeError", contents)
            self.assertNotIn("RuntimeError", terminal.getvalue())
            self.assertNotIn("secret", contents + terminal.getvalue())
