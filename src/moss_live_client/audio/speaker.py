import asyncio
import time
from collections import deque
from threading import Lock

from .chunk import AudioChunk


class Speaker:
    def __init__(self, device, rate: int, on_completed, on_stopped):
        self.device = device
        self.rate = rate
        self.on_completed = on_completed
        self.on_stopped = on_stopped
        self.stream = None
        self._lock = Lock()
        self._queue = deque()
        # 服务端分块和声卡缓冲区大小不同，记录队首片段已写入的字节数。
        self._offset = 0
        # 片段开始写入声卡后，按声卡时钟记录预计的播放起止时间。
        self._scheduled = deque()

    def start(self):
        import sounddevice as sd

        self._loop = asyncio.get_running_loop()
        self.stream = sd.RawOutputStream(
            device=self.device,
            samplerate=self.rate,
            channels=1,
            dtype="int16",
            blocksize=self.rate // 100,
            callback=self._render,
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

    def enqueue(self, chunk: AudioChunk):
        with self._lock:
            self._queue.append(chunk)

    def _render(self, output, frames, timing, status):
        self._last_callback = time.monotonic()
        output[:] = bytes(len(output))
        with self._lock:
            # 写入缓冲区后声音还未必播出，等声卡时钟走到片段末尾才确认。
            if self._scheduled and self._scheduled[0][2] <= timing.currentTime:
                self._loop.call_soon_threadsafe(self._confirm, timing.currentTime)

            pos = 0
            while self._queue and pos < len(output):
                chunk = self._queue[0]
                if self._offset == 0:
                    start = timing.outputBufferDacTime + pos / (2 * self.rate)
                    self._scheduled.append(
                        (chunk, start, start + len(chunk.audio) / (2 * self.rate))
                    )
                count = min(len(output) - pos, len(chunk.audio) - self._offset)
                output[pos : pos + count] = chunk.audio[self._offset : self._offset + count]
                pos += count
                self._offset += count
                if self._offset == len(chunk.audio):
                    self._queue.popleft()
                    self._offset = 0

    def _confirm(self, now):
        with self._lock:
            while self._scheduled and self._scheduled[0][2] <= now:
                chunk, _, _ = self._scheduled.popleft()
                self.on_completed(chunk.response_id, chunk.chunk_id)

    def interrupt(self, response_id: str):
        """只清理指定回答的本地队列，已交给声卡的音频由系统处理。"""
        with self._lock:
            now = self.stream.time
            played_ms = 0
            # 先补报已完整播完的片段。停止回执只计入首个未播完片段的已播时长。
            for chunk, start, end in self._scheduled:
                if chunk.response_id != response_id:
                    continue
                if end <= now:
                    self.on_completed(response_id, chunk.chunk_id)
                else:
                    played_ms = max(0, round((now - start) * 1000))
                    break
            if self._queue and self._queue[0].response_id == response_id:
                self._offset = 0
            self._queue = deque(c for c in self._queue if c.response_id != response_id)
            self._scheduled = deque(s for s in self._scheduled if s[0].response_id != response_id)
        self.on_stopped(response_id, played_ms)

    def clear(self):
        with self._lock:
            self._queue.clear()
            self._scheduled.clear()
            self._offset = 0

    def stop(self):
        if self.stream:
            self.stream.close()
            self.stream = None
        self.clear()
