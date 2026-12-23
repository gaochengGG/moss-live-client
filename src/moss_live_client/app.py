import asyncio

from .audio.microphone import Microphone
from .audio.speaker import Speaker
from .config import Config
from .logger import logger
from .moss.client import MossClient


class App:
    def __init__(self, config: Config):
        self.client = MossClient(config.moss)
        self.mic = Microphone(config.audio.microphone, 16000, self.client.send_audio)
        self.speaker = Speaker(config.audio.speaker, 48000, self.client.chunk_completed,
                               self.client.playback_stopped)
        self.client.on_audio = self.speaker.enqueue
        self.client.on_interrupt = self.speaker.interrupt
        self.client.on_usage = lambda usage: logger.info("本次连接用量 {}", usage)
        self.client.on_question = self._question
        self.client.on_answer = self._answer

    @staticmethod
    def _question(text, turn, revised):
        prefix = f"[修订 {turn}] " if revised else ""
        logger.bind(role="用户").info("{}{}", prefix, text)

    @staticmethod
    def _answer(text, interrupted):
        logger.bind(role="助手").info("{}{}", text, " [已打断]" if interrupted else "")

    async def run(self):
        try:
            self.mic.start()
            self.speaker.start()
            logger.info("音频设备已就绪")
            await self.client.connect()
            await self.client.run()
        finally:
            self.mic.stop()
            self.speaker.stop()
            await self.client.disconnect()
