import asyncio
import time


class Microphone:
    def __init__(self, device, rate: int, on_audio):
        self.device = device
        self.rate = rate
        self.on_audio = on_audio
        self.stream = None

    def start(self):
        import sounddevice as sd

        loop = asyncio.get_running_loop()

        def capture(data, frames, timing, status):
            self._last_callback = time.monotonic()
            # PortAudio 会复用缓冲区，先在采集线程复制音频，再交给事件循环。
            loop.call_soon_threadsafe(self.on_audio, bytes(data))

        self.stream = sd.RawInputStream(
            device=self.device,
            samplerate=self.rate,
            channels=1,
            dtype="int16",
            blocksize=self.rate // 50,
            callback=capture,
        )
        self._last_callback = time.monotonic()
        self.stream.start()

    @property
    def active(self):
        import sounddevice as sd

        try:
            return self.stream.active and time.monotonic() - self._last_callback < 2
        except sd.PortAudioError:
            return False

    def stop(self):
        if self.stream:
            self.stream.close()
            self.stream = None
