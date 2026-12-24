import asyncio
import json

from websockets.exceptions import ConnectionClosed

from .audio.aec import AEC
from .audio.microphone import Microphone
from .audio.speaker import Speaker
from .config import Config
from .logger import logger
from .moss.client import MossClient
from .tools import core as tools
from .video.camera import Video


class App:
    """协调设备和会话。音视频数据通过回调直接在设备和 MossClient 之间传递。"""

    def __init__(self, config: Config):
        self._robot_enabled = config.robot.enabled
        self.client = MossClient(
            config.moss, config.video if config.video.enabled else None, tools.TOOLS.values()
        )
        self._calls = {}
        self.client.on_tool = self._start_tool
        self.client.on_cancel = self._cancel_tool
        self.video = None
        self._paused = False
        if config.video.enabled:
            self.video = Video(
                config.video,
                self.client.audio_samples,
                self.client.send_video,
                self.client.close_video,
            )
        self.aec = None
        on_audio = self.client.send_audio
        if config.audio.aec.enabled:
            self.aec = AEC(config.audio.aec, on_audio)
            on_audio = self.aec.process
        self.mic = Microphone(config.audio.microphone, 16000, on_audio)
        self.speaker = Speaker(
            config.audio.speaker, 48000, self.client.chunk_completed, self.client.playback_stopped
        )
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
        # 配置会话时就可能收到待机通知，此时视频还没启动。麦克风始终保持采集。
        self._paused = paused
        if self.video and self.client.video_stream:
            if paused:
                self.video.pause()
            else:
                self.video.resume()
        logger.info("进入语音待机" if paused else "语音唤醒")

    def _notify(self, text: str):
        # 工具可能从工作线程发来通知，发送队列只在事件循环中操作。
        self._loop.call_soon_threadsafe(self.client.speak, text)

    def _start_tool(self, call_id, name, arguments):
        # 接收循环只负责启动任务，工具执行期间仍能收到插话、改参和取消事件。
        self._calls[call_id] = asyncio.create_task(self._execute(call_id, name, arguments))

    def _cancel_tool(self, call_id):
        task = self._calls.pop(call_id, None)
        if task:
            task.cancel()
            logger.info("取消工具调用 {}", call_id)

    async def _execute(self, call_id, name, arguments):
        tool = tools.TOOLS.get(name)
        logger.info(
            "工具 {} [{}] 参数 {}", name, tool.execution_mode if tool else "未知", arguments
        )
        try:
            if not tool:
                raise ValueError(f"未注册工具 {name}")
            result = await tool.execute(arguments)
            output = result if isinstance(result, str) else json.dumps(result, ensure_ascii=False)
        except Exception as exc:  # noqa: BLE001 - 自定义工具的异常不能中断通话
            output = f"工具执行失败，{exc}"
            logger.exception("工具 {} 异常", name, file_only=True)

        # 同步函数可能仍在工作，旧连接或旧版本的结果不得回传。
        if self._calls.get(call_id) is asyncio.current_task():
            del self._calls[call_id]
            logger.info("工具 {} 返回 {}", name, output)
            self.client.tool_result(call_id, output)

    async def _stop_audio(self):
        self.mic.stop()
        self.speaker.stop()
        if self.aec:
            await self.aec.stop()

    async def _start_audio(self):
        import sounddevice as sd

        waiting = False
        while True:
            try:
                self.mic.start()
                self.speaker.start()
                if self.aec:
                    self.aec.start()
                logger.info("音频设备已就绪")
                logger.bind(file_only=True).debug(
                    "麦克风 {} 16 kHz，扬声器 {} 48 kHz",
                    self.mic.stream.device,
                    self.speaker.stream.device,
                )
                return
            except (sd.PortAudioError, ValueError) as exc:
                await self._stop_audio()
                if not waiting:
                    logger.warning("等待音频设备就绪，{}", exc)
                    waiting = True
                await asyncio.sleep(2)

            # 刷新设备列表时只重试失败的步骤，避免初始化失败后重复终止 PortAudio。
            for step in (sd._terminate, sd._initialize):
                while True:
                    try:
                        step()
                        break
                    except sd.PortAudioError:
                        await asyncio.sleep(2)

    async def _session(self):
        self._paused = False
        await self.client.connect()
        if self.video and self.client.video_stream:
            self.video.start(self.client.video_stream)
            if not self._paused:
                self.video.resume()
        await self.client.run()

    async def _call(self):
        """管理一次连接。网络断开时清理本次通话的数据，保留正常工作的设备。"""
        session = asyncio.create_task(self._session())
        try:
            while not session.done():
                await asyncio.wait([session], timeout=1)
                if not self.mic.active or not self.speaker.active:
                    logger.warning("音频设备已断开，等待恢复")
                    await self._stop_audio()
                    return
            # wait 只等待任务结束，在这里取出异常，交给 run 判断是否重连。
            session.result()
        except asyncio.CancelledError:
            await self._stop_audio()
            raise
        finally:
            for call_id in list(self._calls):
                self._cancel_tool(call_id)
            session.cancel()
            await asyncio.gather(session, return_exceptions=True)
            if self.video:
                self.video.pause()
            self.speaker.clear()
            await self.client.disconnect()

    async def run(self):
        self._loop = asyncio.get_running_loop()
        tools.on_notify = self._notify
        try:
            tools.init_tools(robot_enabled=self._robot_enabled)
            while True:
                if self.mic.stream is None:
                    await self._start_audio()
                try:
                    await self._call()
                except ConnectionClosed as exc:
                    if exc.rcvd and exc.rcvd.code == 1008:
                        raise ValueError(f"会话被拒绝，{exc.rcvd.reason}") from exc
                    logger.warning("连接断开，{}", exc)
                except (OSError, asyncio.TimeoutError) as exc:
                    logger.warning("连接异常，{}", exc or type(exc).__name__)
                await asyncio.sleep(2)
                logger.info("正在重新连接")
        finally:
            tools.on_notify = None
            await self._stop_audio()
            if self.video:
                await self.video.stop()
            tools.close_tools()
