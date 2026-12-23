import asyncio
import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from moss_live_client.audio.chunk import AudioChunk
from moss_live_client.audio.speaker import Speaker
from moss_live_client.config import MossConfig
from moss_live_client.moss.client import MossClient


class AudioTests(unittest.TestCase):
    def setUp(self):
        self.client = MossClient(MossConfig())
        self.client._outbox = asyncio.Queue()
        self.ids = {"run_id": "r", "turn_id": "t"}

    def messages(self):
        q = self.client._outbox
        return [json.loads(q.get_nowait()) for _ in range(q.qsize())]

    def test_playback_waits_for_both(self):
        for done_first in [True, False]:
            self.client._turns["r"] = "t"
            self.client._pending["r"] = {"c"}
            if done_first:
                self.client._event("response.audio.done", self.ids)
                self.assertEqual(self.messages(), [])
            self.client.chunk_completed("r", "c")
            if not done_first:
                self.client._event("response.audio.done", self.ids)
            events = self.messages()
            self.assertEqual(
                [m["action"] for m in events], ["playback.chunk.completed", "playback.completed"]
            )
            self.assertEqual(events[0]["chunk_id"], "c")

    def test_interrupt(self):
        speaker = Speaker(None, 1000, Mock(), Mock())
        speaker.stream = SimpleNamespace(time=1.007)
        speaker.enqueue(AudioChunk(b"a" * 8, "a", "1"))
        speaker.enqueue(AudioChunk(b"b" * 24, "a", "2"))
        speaker.enqueue(AudioChunk(b"c" * 4, "b", "3"))
        out = bytearray(20)
        speaker._render(out, 10, SimpleNamespace(currentTime=0.9, outputBufferDacTime=1), None)
        self.assertEqual(out, b"a" * 8 + b"b" * 12)
        speaker.interrupt("a")
        speaker.on_completed.assert_called_once_with("a", "1")
        speaker.on_stopped.assert_called_once_with("a", 3)
        speaker._render(out, 10, SimpleNamespace(currentTime=1.01, outputBufferDacTime=1.1), None)
        self.assertEqual(out, b"c" * 4 + bytes(16))
