import asyncio
import unittest
from unittest.mock import AsyncMock, Mock, patch

from moss_live_client.app import App
from moss_live_client.config import AudioConfig, Config, MossConfig, VideoConfig


class AppTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.app = App(Config(MossConfig(), AudioConfig(), VideoConfig()))
        self.app.mic = Mock(active=True)
        self.app.speaker = Mock(active=True)
        self.app.client = AsyncMock()

    async def test_audio_start_failure_retries_before_connection(self):
        self.app.mic.start.side_effect = [ValueError("device"), None]
        with (
            patch.dict("sys.modules", sounddevice=Mock(PortAudioError=RuntimeError)),
            patch("asyncio.sleep"),
        ):
            await self.app._start_audio()
        self.assertEqual(self.app.mic.start.call_count, 2)
        self.app.speaker.start.assert_called_once()
        self.app.client.connect.assert_not_called()

    async def test_audio_refresh_retries_only_the_failed_step(self):
        sd = Mock(PortAudioError=RuntimeError)
        sd._terminate.side_effect = [RuntimeError("terminate"), None]
        sd._initialize.side_effect = [RuntimeError("initialize"), None]
        self.app.mic.start.side_effect = [ValueError("device"), None]
        with patch.dict("sys.modules", sounddevice=sd), patch("asyncio.sleep"):
            await self.app._start_audio()
        self.assertEqual(sd._terminate.call_count, 2)
        self.assertEqual(sd._initialize.call_count, 2)
        self.app.speaker.start.assert_called_once()

    async def test_reconnect_after_handshake_timeout(self):
        # Python 3.10 的 asyncio.TimeoutError 不属于 OSError。
        self.app.client.connect.side_effect = [asyncio.TimeoutError, asyncio.CancelledError]
        with patch("asyncio.sleep"), self.assertRaises(asyncio.CancelledError):
            await self.app.run()
        self.assertEqual(self.app.client.connect.await_count, 2)

    async def test_voice_devices_survive_network_loss(self):
        self.app.client.run.side_effect = ConnectionError
        with self.assertRaises(ConnectionError):
            await self.app._call()
        self.app.client.disconnect.assert_awaited_once()
        self.app.speaker.clear.assert_called_once()
        self.app.mic.stop.assert_not_called()

    async def test_audio_failure_closes_session(self):
        self.app.mic.active = False
        await self.app._call()
        self.app.client.disconnect.assert_awaited_once()
        self.app.mic.stop.assert_called_once()
        self.app.speaker.stop.assert_called_once()
