import asyncio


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
            loop.call_soon_threadsafe(self.on_audio, bytes(data))

        self.stream = sd.RawInputStream(
            device=self.device, samplerate=self.rate, channels=1, dtype="int16",
            blocksize=self.rate // 50, callback=capture,
        )
        self.stream.start()

    def stop(self):
        if self.stream:
            self.stream.close()
            self.stream = None
