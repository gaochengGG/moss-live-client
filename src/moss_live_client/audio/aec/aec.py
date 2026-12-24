import asyncio
import ctypes

from ...config import AECConfig
from ...logger import logger
from .pulse_monitor import PulseMonitor

# 16 kHz 单声道，WebRTC 每次处理 10 ms。
_Frame = ctypes.c_int16 * 160
_MAX_FAILURES = 5


class AEC:
    """在同一个事件循环中接收播放参考和麦克风音频。"""

    def __init__(self, config: AECConfig, on_audio):
        self._monitor = PulseMonitor(config.monitor)
        self._delay_ms = config.delay_ms
        self._on_audio = on_audio
        self._task = None
        self._ready = False

    def start(self):
        self._failures = 0
        self._task = asyncio.create_task(self._run())

    async def stop(self):
        if self._task:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
            self._task = None

    async def _run(self):
        self._stream = None
        try:
            from .webrtc_apm import WebRTCAudioProcessing, create_default_config

            self._apm = WebRTCAudioProcessing()
            config = create_default_config()
            config.echo.enabled = True
            if self._apm.apply_config(config) != 0:
                raise RuntimeError("WebRTC 回声消除配置失败")
            self._stream = self._apm.create_stream_config(16000, 1)
            await self._monitor.run(self._render)
        except Exception as exc:  # noqa: BLE001 - 参考采集或引擎不可用时保持对话
            logger.warning("回声消除不可用，改用原始麦克风音频，{}", exc)
        finally:
            self._ready = False
            if self._stream is not None:
                self._apm.destroy_stream_config(self._stream)
            self._apm = None

    def _render(self, pcm: bytes):
        # 取消任务要等到下一次异步等待，管道里可能还有已经读到的参考块。
        if self._failures >= _MAX_FAILURES:
            return
        try:
            self._process_block(pcm, render=True)
            if not self._ready:
                logger.info("回声消除已启用，参考源 {}", self._monitor.device)
            self._ready = True
        except Exception as exc:  # noqa: BLE001
            self._ready = False
            self._failed(exc)

    def process(self, pcm: bytes):
        # 首块参考到达前和故障旁路期间，原样转发。整块处理成功才替换原音频。
        if self._ready:
            try:
                pcm = self._process_block(pcm, render=False)
                self._failures = 0
            except Exception as exc:  # noqa: BLE001
                self._failed(exc)
        self._on_audio(pcm)

    def _process_block(self, pcm: bytes, *, render: bool):
        if len(pcm) != 640:
            raise ValueError("AEC 需要 20 ms 的 PCM16 音频")
        process = self._apm.process_reverse_stream if render else self._apm.process_stream
        output = bytearray(640)
        for offset in (0, 320):
            if not render:
                self._apm.set_stream_delay_ms(self._delay_ms)
            source = _Frame.from_buffer_copy(pcm, offset)
            target = _Frame.from_buffer(output, offset)
            result = process(source, self._stream, self._stream, target)
            if result != 0:
                raise RuntimeError(f"WebRTC 音频处理失败，返回码 {result}")
        return bytes(output)

    def _failed(self, exc):
        self._failures += 1
        if self._failures >= _MAX_FAILURES:
            logger.error("回声消除连续失败 {} 次，改用原始麦克风音频，{}", self._failures, exc)
            self._ready = False
            self._task.cancel()
