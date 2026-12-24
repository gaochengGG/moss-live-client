import asyncio
import unittest
from unittest.mock import AsyncMock, Mock, call, patch

from moss_live_client.app import App
from moss_live_client.audio.aec import AEC
from moss_live_client.config import AECConfig, AudioConfig, Config, MossConfig, VideoConfig


class AECTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        # 用可控的管道代替系统音频服务，测试无需声卡或动态库。
        self.pipe = asyncio.StreamReader()
        self.child = Mock(stdout=self.pipe, returncode=None, communicate=AsyncMock())
        spawn = patch("asyncio.create_subprocess_exec", return_value=self.child)
        self.spawn = spawn.start()
        self.addCleanup(spawn.stop)
        engine = patch("moss_live_client.audio.aec.webrtc_apm.WebRTCAudioProcessing")
        self.engine = engine.start()
        self.addCleanup(engine.stop)
        self.apm = self.engine.return_value
        self.apm.apply_config.return_value = 0
        self.apm.process_reverse_stream.return_value = 0
        self.apm.process_stream.return_value = 0
        self.sent = []
        self.aec = AEC(AECConfig(enabled=True, delay_ms=80), self.sent.append)
        self.addAsyncCleanup(self.aec.stop)

    async def test_reference_and_capture(self):
        self.aec.start()
        self.pipe.feed_data(b"a" * 200)
        await asyncio.sleep(0)
        self.assertIn("--device=@DEFAULT_MONITOR@", self.spawn.call_args.args)
        self.apm.process_reverse_stream.assert_not_called()
        self.pipe.feed_data(b"a" * 120 + b"b" * 320)
        await asyncio.sleep(0)
        frames = self.apm.process_reverse_stream.call_args_list
        self.assertEqual([bytes(c.args[0]) for c in frames], [b"a" * 320, b"b" * 320])
        self.assertEqual(self.sent, [])

        def clean(source, input_config, output_config, target):
            target[0] = source[0]
            return 0

        self.apm.process_stream.side_effect = clean
        self.aec.process(b"c" * 320 + b"d" * 320)
        self.assertEqual(self.sent, [b"cc" + bytes(318) + b"dd" + bytes(318)])
        self.assertEqual(self.apm.set_stream_delay_ms.call_args_list, [call(80), call(80)])
        await self.aec.stop()
        self.child.terminate.assert_called_once()
        self.child.communicate.assert_awaited_once()
        self.apm.destroy_stream_config.assert_called_once()

    async def test_init_failure_and_reference_eof(self):
        self.engine.side_effect = OSError("缺少动态库")
        self.aec.start()
        await self.aec._task
        self.spawn.assert_not_called()
        self.aec.process(b"x" * 640)
        await self.aec.stop()

        self.engine.side_effect = None
        self.aec.start()
        self.pipe.feed_data(bytes(640))
        self.pipe.feed_eof()
        await self.aec._task
        self.aec.process(b"y" * 640)
        self.assertEqual(self.sent, [b"x" * 640, b"y" * 640])
        self.spawn.assert_awaited_once()
        self.apm.destroy_stream_config.assert_called_once()

    async def test_failure_forwards_whole_block_and_disables_after_five(self):
        self.aec.start()
        self.pipe.feed_data(bytes(640))
        await asyncio.sleep(0)
        raw = b"x" * 640
        # 先让第二个 10 ms 帧失败，再成功处理一整块，连续失败计数应清零。
        self.apm.process_stream.side_effect = [0, -1, 0, 0] + [-1] * 5
        for _ in range(8):
            self.aec.process(raw)
        self.assertEqual(self.sent, [raw, bytes(640)] + [raw] * 6)
        self.assertEqual(self.apm.process_stream.call_count, 9)
        await asyncio.sleep(0)
        self.child.terminate.assert_called_once()

    async def test_reference_failure_stops_buffered_blocks(self):
        self.apm.process_reverse_stream.return_value = -1
        self.pipe.feed_data(bytes(640 * 8))
        self.aec.start()
        await asyncio.sleep(0)
        self.aec.process(b"x" * 640)
        self.assertEqual(self.sent, [b"x" * 640])
        self.assertEqual(self.apm.process_reverse_stream.call_count, 5)
        self.apm.process_stream.assert_not_called()

    async def test_app_wiring_and_reconnect(self):
        config = Config(MossConfig(), AudioConfig(), VideoConfig())
        app = App(config)
        self.assertEqual(app.mic.on_audio, app.client.send_audio)
        config.audio.aec = AECConfig(enabled=True, monitor="usb.monitor")
        app = App(config)
        self.assertEqual(app.mic.on_audio, app.aec.process)
        app.mic = Mock(active=True)
        app.speaker = Mock(active=True)
        app.client = AsyncMock()
        app.client.run.side_effect = ConnectionError
        with patch.dict("sys.modules", sounddevice=Mock(PortAudioError=RuntimeError)):
            await app._start_audio()
            try:
                with self.assertRaises(ConnectionError):
                    await app._call()
                self.assertIn("--device=usb.monitor", self.spawn.call_args.args)
                self.child.terminate.assert_not_called()
            finally:
                await app._stop_audio()
            await app._start_audio()
            await asyncio.sleep(0)
            await app._stop_audio()
        self.assertEqual(self.spawn.await_count, 2)
        self.assertEqual(self.child.terminate.call_count, 2)
