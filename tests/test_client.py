import json
import unittest
from unittest.mock import AsyncMock, patch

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
        self.connect = self.enterContext(patch("moss_live_client.moss.client.connect",
                                                new=AsyncMock(return_value=self.ws)))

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
        self.assertEqual([r["action"] for r in requests], [
            "attach_session", "change_voice", "session.update", "media.configure",
            "media.output.configure", "session.close",
        ])
        self.assertNotIn("secret", str(requests))
        self.assertNotIn("secret", self.connect.call_args.args[0])
        self.assertEqual(self.usage, [{"total_duration_ms": 50}])

    async def test_bad_voice(self):
        self.ws.recv.side_effect = [
            event("session_attached", session_id="abc"), event("voice_changed", name="wrong"),
            event("session.closed"),
        ]
        with self.assertRaises(ValueError):
            await self.client.connect()
        await self.client.disconnect()
        self.ws.close.assert_awaited_once()
