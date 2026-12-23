import asyncio
import json
import struct
import unittest
from unittest.mock import Mock, patch

import av
import numpy as np

from moss_live_client.config import MossConfig, VideoConfig
from moss_live_client.moss.client import MossClient
from moss_live_client.video.camera import Video
from moss_live_client.video.encoder import VideoEncoder

STREAM = {
    "codec": "vp8",
    "max_long_side": 320,
    "fps": 10,
    "bitrate_kbps": 400,
    "keyframe_interval_ms": 5000,
}


class VideoTests(unittest.TestCase):
    def test_vp8(self):
        image = np.zeros((480, 640, 3), dtype=np.uint8)
        encoder = VideoEncoder(STREAM)
        payload, key = encoder.encode(image)
        self.assertTrue(key)
        decoder = av.CodecContext.create("vp8", "r")
        (decoded,) = decoder.decode(av.Packet(payload))
        self.assertEqual((decoded.width, decoded.height), (320, 240))
        encoder.close()
        self.assertTrue(encoder.encode(image)[1])

    def test_tagged_audio_and_video(self):
        client = MossClient(MossConfig(), VideoConfig(enabled=True))
        client._outbox = asyncio.Queue()
        client.video_stream = STREAM
        client.send_audio(bytes(640))
        client.send_video(b"frame", client.audio_samples(), True)
        client.close_video()
        get = client._outbox.get_nowait
        self.assertEqual(get(), bytes(641))
        self.assertTrue(json.loads(get())["enabled"])
        self.assertEqual(get(), struct.pack("<BQB", 5, 320, 1) + b"frame")
        self.assertFalse(json.loads(get())["enabled"])


class CameraTests(unittest.IsolatedAsyncioTestCase):
    async def test_reopen_after_camera_loss(self):
        frame = np.zeros((120, 160, 3), dtype=np.uint8)
        on_frame = Mock()
        video = Video(VideoConfig(), lambda: 320, on_frame, Mock())
        video._stream = STREAM
        video.resume()
        video._read = Mock(side_effect=[OSError("camera"), frame])

        async def immediate(func, *args):
            return func(*args)

        async def tick(_):
            if on_frame.called:
                video._stopping = True

        with patch("asyncio.to_thread", immediate), patch("asyncio.sleep", tick):
            await asyncio.wait_for(video._capture(), 2)
        video.on_unavailable.assert_called_once()
        on_frame.assert_called_once()
        self.assertEqual(on_frame.call_args.args[1:], (320, True))
