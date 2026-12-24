import json
import os
import tempfile
import unittest
from contextlib import contextmanager, redirect_stderr
from io import StringIO
from pathlib import Path

from moss_live_client.config import load_config
from moss_live_client.logger import configure_logging, logger
from moss_live_client.moss.protocol import session_options


@contextmanager
def temporary_working_directory():
    previous = Path.cwd()
    with tempfile.TemporaryDirectory() as folder:
        os.chdir(folder)
        try:
            yield
        finally:
            os.chdir(previous)


class ConfigTests(unittest.TestCase):
    def test_defaults_and_invalid_values(self):
        with temporary_working_directory():
            path = Path("config.local.json")
            with self.assertRaises(ValueError):
                load_config()
            path.write_text('{"moss":{"api_key":"secret"}}')
            config = load_config()
            self.assertNotIn("secret", repr(config))
            self.assertEqual(config.moss.idle_timeout_s, 30)
            self.assertFalse(config.video.enabled)
            self.assertFalse(config.robot.enabled)
            self.assertFalse(config.audio.aec.enabled)
            self.assertIsNone(config.audio.aec.monitor)
            self.assertEqual(config.audio.aec.delay_ms, 100)
            aec = {"enabled": True, "monitor": "usb.monitor", "delay_ms": 60}
            path.write_text(json.dumps({"moss": {"api_key": "secret"}, "audio": {"aec": aec}}))
            self.assertEqual(vars(load_config().audio.aec), aec)
            path.write_text('{"moss":{"api_key":"secret"},"robot":{"enabled":true}}')
            self.assertTrue(load_config().robot.enabled)
            for bad in (
                {"moss": {"idle_timeout_s": 4}},
                {"video": {"fps": 31}},
                {"robot": {"enabled": "false"}},
                {"audio": {"speaker": False}},
                {"audio": {"aec": {"enabled": "false"}}},
                {"audio": {"aec": {"delay_ms": -1}}},
                {"audio": {"aec": {"monitor": 1}}},
                {"moss": {"speed": 2}},
                {"moss": {"prompts": "default"}},
                {"moss": {"prompts": {"persona": "小麦"}}},
                {"moss": {"prompts": {"instructions": {}}}},
                {"moss": {"prompts": {"model": "other"}}},
            ):
                bad.setdefault("moss", {})["api_key"] = "secret"
                path.write_text(json.dumps(bad))
                with self.assertRaises(ValueError):
                    load_config()

    def test_prompts_in_session(self):
        persona = {"name": "小麦", "prompt": "你是一名科学讲解员。"}
        instructions = "先回答问题。\n再举例说明。"
        with temporary_working_directory():
            for prompts in (
                {"persona": persona, "instructions": instructions},
                {"persona": None, "instructions": instructions},
                {"persona": persona},
            ):
                data = {"moss": {"api_key": "secret", "prompts": prompts}}
                Path("config.local.json").write_text(json.dumps(data))
                options = session_options(load_config().moss)
                self.assertNotIn("prompts", options)
                for key in ("persona", "instructions"):
                    if prompts.get(key) is None:
                        self.assertNotIn(key, options)
                    else:
                        self.assertEqual(options[key], prompts[key])

    def test_logging(self):
        terminal = StringIO()
        with temporary_working_directory(), redirect_stderr(terminal):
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
