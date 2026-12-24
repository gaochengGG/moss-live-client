import asyncio
from contextlib import suppress


class PulseMonitor:
    """只采集系统输出的参考音频，不参与播放。"""

    def __init__(self, monitor: str | None):
        self.device = monitor or "@DEFAULT_MONITOR@"

    async def run(self, on_audio):
        process = await asyncio.create_subprocess_exec(
            "parec",
            f"--device={self.device}",
            "--raw",
            "--format=s16le",
            "--rate=16000",
            "--channels=1",
            "--latency-msec=20",
            "--process-time-msec=20",
            stdout=asyncio.subprocess.PIPE,
        )
        try:
            while True:
                # 管道可能分多次返回数据，凑齐 20 ms 单声道 PCM16 再交给 AEC。
                on_audio(await process.stdout.readexactly(640))
        except asyncio.IncompleteReadError as exc:
            raise RuntimeError(f"播放参考音频中断，{self.device}") from exc
        finally:
            if process.returncode is None:
                with suppress(ProcessLookupError):
                    process.terminate()
            await process.communicate()
