import asyncio
import json
import unittest
from unittest.mock import AsyncMock, patch

from websockets.exceptions import InvalidMessage

from moss_live_client.config import MossConfig
from moss_live_client.moss.client import MossClient


def event(action, **data):
    return json.dumps({"action": action, "data": data})


class ClientTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.ws = AsyncMock()
        self.client = MossClient(MossConfig("secret", voice_name="test", speed=1.2))
        self.usage = []
        self.client.on_usage = self.usage.append
        connect = patch("moss_live_client.moss.client.connect", new=AsyncMock(return_value=self.ws))
        self.connect = connect.start()
        self.addCleanup(connect.stop)

    async def test_handshake(self):
        self.ws.recv.side_effect = [
            event("session_attached", session_id="abc"),
            event("voice_changed", name="test"),
            event("session.updated", error=""),
            event("media.configured", error=""),
            event("media.output.configured"),
            event("session.closed", usage={"total_duration_ms": 50}),
        ]
        await self.client.connect()
        await self.client.disconnect()
        requests = [json.loads(c.args[0]) for c in self.ws.send.call_args_list]
        self.assertEqual(
            [r["action"] for r in requests],
            [
                "attach_session",
                "change_voice",
                "session.update",
                "media.configure",
                "media.output.configure",
                "session.close",
            ],
        )
        self.assertNotIn("secret", str(requests))
        self.assertNotIn("secret", self.connect.call_args.args[0])
        self.assertEqual(self.usage, [{"total_duration_ms": 50}])

    async def test_handshake_retries_only_on_eof(self):
        interrupted = InvalidMessage("握手中断")
        interrupted.__cause__ = EOFError()
        self.connect.side_effect = [interrupted, InvalidMessage("响应格式错误")]
        with self.assertRaises(ConnectionError):
            await self.client.connect()
        with self.assertRaises(InvalidMessage):
            await self.client.connect()

    async def test_bad_voice(self):
        self.ws.recv.side_effect = [
            event("session_attached", session_id="abc"),
            event("voice_changed", name="wrong"),
            event("session.closed"),
        ]
        with self.assertRaises(ValueError):
            await self.client.connect()
        await self.client.disconnect()
        self.ws.close.assert_awaited_once()

    async def test_disconnect_timeout_still_closes_socket(self):
        self.client.ws = self.ws
        self.ws.recv.side_effect = asyncio.TimeoutError
        await self.client.disconnect()
        self.ws.close.assert_awaited_once()
        self.assertIsNone(self.client.ws)

    async def test_voice_round_trip(self):
        messages = asyncio.Queue()
        self.ws.recv.side_effect = messages.get
        answers = []
        self.client.on_answer = lambda *args: answers.append(args)
        self.client.on_audio = lambda c: self.client.chunk_completed(c.response_id, c.chunk_id)
        self.client.ws = self.ws
        task = asyncio.create_task(self.client.run())
        await asyncio.sleep(0)
        self.client.send_audio(bytes(640))
        for run in ("first", "second"):
            ids = {"run_id": run, "turn_id": run}
            for message in (
                event("response.audio.context", **ids, chunk_id="c"),
                bytes(960),
                event("response.audio.done", **ids),
                event("output.transcript.done", **ids, text=run),
                event("response.ended", **ids, status="completed"),
            ):
                messages.put_nowait(message)
        await asyncio.sleep(0)
        messages.put_nowait(event("session.closed"))
        await asyncio.wait_for(task, 1)
        self.assertEqual(answers, [("first", False), ("second", False)])
        sent = [c.args[0] for c in self.ws.send.call_args_list]
        self.assertEqual(sent[1], bytes(640))
        self.assertEqual(
            [json.loads(s)["action"] for s in sent[2:]],
            ["playback.chunk.completed", "playback.completed"] * 2,
        )

    async def test_interrupted_text_and_standby(self):
        answers = []
        standby = []
        self.client.on_answer = lambda *args: answers.append(args)
        self.client.on_standby = standby.append
        self.client._event("session.paused", {})
        self.client._event("session.resumed", {})
        self.client._event("output.transcript.done", {"run_id": "a", "text": "完整回复"})
        self.client._event("response.interrupted", {"run_id": "a", "text": "完整"})
        self.assertEqual(answers, [("完整", True)])
        self.assertEqual(standby, [True, False])

    async def test_resume_and_fallback(self):
        self.client.session_id = "old"
        self.client._pending["r"] = {"c"}
        self.ws.recv.side_effect = [
            event("error", error={"code": "service_unavailable"}),
            event("session.closed"),
            event("error", error={"code": "session_expired"}),
            event("session.closed"),
            event("error", error={"code": "insufficient_credits"}),
            event("session.closed"),
        ]
        for error in (ConnectionError, ConnectionError, ValueError):
            with self.assertRaises(error):
                await self.client.connect()
            await self.client.disconnect()
            self.assertFalse(self.client._pending)
        attach = [json.loads(c.args[0]) for c in self.ws.send.call_args_list[::2]]
        self.assertEqual([r["session_id"] for r in attach], ["old", "old", None])

    async def test_server_close_keeps_session_for_reconnect(self):
        self.client.session_id = "resume"
        self.client.ws = self.ws
        self.client._event("session.closing", {"reconnect": True, "reason": "time limit"})
        self.ws.recv.return_value = event("session.closed", usage={"total_duration_ms": 3600000})
        await self.client.disconnect()
        self.ws.send.assert_not_awaited()
        self.assertEqual(self.client.session_id, "resume")
        self.assertEqual(self.usage, [{"total_duration_ms": 3600000}])
