import asyncio

from ..config import VideoConfig
from ..logger import logger
from .encoder import VideoEncoder


class Video:
    def __init__(self, config: VideoConfig, samples, on_frame, on_unavailable):
        self.config = config
        self.samples = samples
        self.on_frame = on_frame
        self.on_unavailable = on_unavailable
        self._task = None
        self._stopping = False
        self._camera = None
        self._encoder = None
        self._stream = None

    def start(self, stream):
        self._stream = stream
        if not self._task:
            self._task = asyncio.create_task(self._capture())

    def pause(self):
        self._encoder = None

    def resume(self):
        if self._stream and not self._encoder:
            # 每次恢复都从关键帧开始。
            self._encoder = VideoEncoder(self._stream)

    def _read(self):
        import cv2

        if self._camera is None:
            cfg = self.config
            self._camera = cv2.VideoCapture(cfg.camera)
            if not self._camera.isOpened():
                raise OSError("无法打开指定摄像头")
            self._camera.set(cv2.CAP_PROP_FRAME_WIDTH, cfg.width)
            self._camera.set(cv2.CAP_PROP_FRAME_HEIGHT, cfg.height)
            self._camera.set(cv2.CAP_PROP_FPS, self._stream["fps"])
        ok, frame = self._camera.read()
        if not ok:
            raise OSError("摄像头未返回画面")
        return frame

    def _release(self):
        if self._camera is not None:
            self._camera.release()
            self._camera = None

    async def _capture(self):
        loop = asyncio.get_running_loop()
        waiting = False
        ready = False
        while not self._stopping:
            if not self._encoder:
                await asyncio.sleep(0.1)
                continue
            start = loop.time()
            encoder = self._encoder
            try:
                frame = await asyncio.to_thread(self._read)
                # 取帧后立即记录音频采样位置，避免把编码耗时算进画面时间戳。
                timestamp = self.samples()
                # 采集或编码期间可能已暂停或重连，旧编码器的画面不能送入新视频流。
                if encoder is not self._encoder:
                    continue
                payload, keyframe = await asyncio.to_thread(encoder.encode, frame)
                if encoder is self._encoder:
                    if not ready:
                        logger.info("摄像头已就绪")
                    ready = True
                    waiting = False
                    self.on_frame(payload, timestamp, keyframe)
            except Exception as exc:  # noqa: BLE001 - 摄像头或编码器失败时继续语音通话
                ready = False
                self._release()
                encoder.close()
                self.on_unavailable()
                if not waiting:
                    logger.warning("视频暂不可用，继续语音通话，{}", exc)
                    logger.exception("摄像头或编码异常", file_only=True)
                    waiting = True
                await asyncio.sleep(2)
                continue
            await asyncio.sleep(max(0, start + 1 / self._stream["fps"] - loop.time()))

    async def stop(self):
        self.pause()
        if self._task:
            self._stopping = True
            await self._task
            self._task = None
        self._release()
