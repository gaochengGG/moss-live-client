import asyncio

from websockets.exceptions import ConnectionClosed

from .audio.microphone import Microphone
from .audio.speaker import Speaker
from .config import Config
from .logger import logger
from .moss.client import MossClient
from .video.camera import Video


class App:
    def __init__(self, config: Config):
        self.client = MossClient(config.moss, config.video if config.video.enabled else None)
        self.video = None
        self._paused = False
        if config.video.enabled:
            self.video = Video(config.video, self.client.audio_samples, self.client.send_video,
                               self.client.close_video)
        self.mic = Microphone(config.audio.microphone, 16000, self.client.send_audio)
        self.speaker = Speaker(config.audio.speaker, 48000, self.client.chunk_completed,
                               self.client.playback_stopped)
        self.client.on_audio = self.speaker.enqueue
        self.client.on_interrupt = self.speaker.interrupt
        self.client.on_usage = lambda usage: logger.info("本次连接用量 {}", usage)
        self.client.on_question = self._question
        self.client.on_answer = self._answer
        self.client.on_standby = self._standby

    @staticmethod
    def _question(text, turn, revised):
        prefix = f"[修订 {turn}] " if revised else ""
        logger.bind(role="用户").info("{}{}", prefix, text)

    @staticmethod
    def _answer(text, interrupted):
        logger.bind(role="助手").info("{}{}", text, " [已打断]" if interrupted else "")

    def _standby(self, paused):
        self._paused = paused
        if self.video and self.client.video_stream:
            if paused:
                self.video.pause()
            else:
                self.video.resume()
        logger.info("进入语音待机" if paused else "语音唤醒")

    def _stop_audio(self):
        self.mic.stop()
        self.speaker.stop()

    async def _start_audio(self):
        import sounddevice as sd

        waiting = False
        while True:
            try:
                self.mic.start()
                self.speaker.start()
                logger.info("音频设备已就绪")
                logger.bind(file_only=True).debug(
                    "麦克风 {} 16 kHz，扬声器 {} 48 kHz",
                    self.mic.stream.device, self.speaker.stream.device,
                )
                return
            except (sd.PortAudioError, ValueError) as exc:
                self._stop_audio()
                if not waiting:
                    logger.warning("等待音频设备就绪，{}", exc)
                    waiting = True
                await asyncio.sleep(2)
                # PortAudio 在初始化时枚举设备，两个流关闭后才能刷新列表。
                sd._terminate()
                sd._initialize()

    async def _session(self):
        self._paused = False
        await self.client.connect()
        if self.video and self.client.video_stream:
            self.video.start(self.client.video_stream)
            if not self._paused:
                self.video.resume()
        await self.client.run()

    async def _call(self):
        session = asyncio.create_task(self._session())
        try:
            while not session.done():
                await asyncio.wait([session], timeout=1)
                if not self.mic.active or not self.speaker.active:
                    logger.warning("音频设备已断开，等待恢复")
                    self._stop_audio()
                    return
            session.result()
        except asyncio.CancelledError:
            self._stop_audio()
            raise
        finally:
            session.cancel()
            await asyncio.gather(session, return_exceptions=True)
            if self.video:
                self.video.pause()
            self.speaker.clear()
            await self.client.disconnect()

    async def run(self):
        try:
            while True:
                if self.mic.stream is None:
                    await self._start_audio()
                try:
                    await self._call()
                except ConnectionClosed as exc:
                    if exc.rcvd and exc.rcvd.code == 1008:
                        raise ValueError(f"会话被拒绝，{exc.rcvd.reason}") from exc
                    logger.warning("连接断开，{}", exc)
                except OSError as exc:
                    logger.warning("连接异常，{}", exc or type(exc).__name__)
                await asyncio.sleep(2)
                logger.info("正在重新连接")
        finally:
            self._stop_audio()
            if self.video:
                await self.video.stop()
