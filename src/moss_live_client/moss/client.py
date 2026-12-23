import asyncio
import json
from urllib.parse import urlencode

from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed, InvalidStatus

from ..config import MossConfig
from ..logger import logger
from . import media, protocol

ENDPOINT = "wss://api.mosi.cn/v1/realtime"


class MossClient:
    def __init__(self, config: MossConfig):
        self.config = config
        self.session_id = None
        self.ws = None
        self.on_usage = None
        self.on_question = self.on_answer = None
        self.on_audio = self.on_interrupt = None
        self._outbox = None
        self._context = None
        self._turns = {}
        self._pending = {}
        self._done = set()
        self._answers = {}
        self.closing = False
        self.closed = False

    async def connect(self):
        self.closing = self.closed = False
        url = ENDPOINT + "?" + urlencode({"model": self.config.model})
        try:
            self.ws = await connect(
                url, additional_headers={"Authorization": f"Bearer {self.config.api_key}"}
            )
        except InvalidStatus as exc:
            status = exc.response.status_code
            if 400 <= status < 500 and status not in (408, 429):
                reason = {401: "认证失败", 402: "余额不足", 403: "无访问权限"}
                raise ValueError(f"HTTP {status} {reason.get(status, '请检查模型和配置')}") from exc
            raise ConnectionError(f"握手失败 HTTP {status}") from exc

        data = await self._request("attach_session", "session_attached", session_id=self.session_id)
        self.session_id = data["session_id"]
        config = self.config
        if config.voice_name:
            voice = await self._request("change_voice", "voice_changed", voice_name=config.voice_name)
            if voice.get("name") != config.voice_name:
                raise ValueError("音色回执与配置不一致")
        await self._request("session.update", "session.updated", session=protocol.session_options(config))
        media = await self._request("media.configure", "media.configured", **protocol.media_options())
        protocol.check_media(media)
        output = {k: getattr(config, k) for k in ("speed", "volume_db") if getattr(config, k) is not None}
        if output:
            await self._request("media.output.configure", "media.output.configured", **output)
        logger.info("MOSS 会话已就绪")

    async def _request(self, action, expected, **params):
        logger.bind(file_only=True).debug("发送 {} {}", action, params)
        await self.ws.send(json.dumps({"action": action, **params}))
        async with asyncio.timeout(15):
            while not self.closed:
                event = json.loads(await self.ws.recv())
                name, data = event["action"], event.get("data") or {}
                if name == expected:
                    logger.bind(file_only=True).debug("收到 {} {}", name, data)
                    if data.get("error"):
                        raise ValueError(f"{action} 配置失败，{data['error']}")
                    return data
                self._event(name, data)
        raise ConnectionError("配置期间连接结束")

    async def run(self):
        await self.ws.send('{"action":"mic_state","enabled":true}')
        self._outbox = asyncio.Queue()
        sender = asyncio.create_task(self._send())
        receiver = asyncio.create_task(self._receive())
        try:
            done, _ = await asyncio.wait([sender, receiver], return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.result()
        finally:
            self._outbox = None
            sender.cancel()
            receiver.cancel()
            await asyncio.gather(sender, receiver, return_exceptions=True)

    async def _send(self):
        while True:
            await self.ws.send(await self._outbox.get())

    async def _receive(self):
        while not self.closed:
            message = await self.ws.recv()
            if isinstance(message, bytes):
                chunk = media.audio_chunk(self._context, message)
                self._context = None
                self._pending.setdefault(chunk.response_id, set()).add(chunk.chunk_id)
                self.on_audio(chunk)
            else:
                event = json.loads(message)
                self._event(event["action"], event.get("data") or {})

    def send_audio(self, pcm):
        if self._outbox is not None and not self.closing:
            self._outbox.put_nowait(pcm)

    def _send_event(self, action, **data):
        if self._outbox is not None and not self.closing:
            self._outbox.put_nowait(json.dumps({"action": action, **data}))

    def chunk_completed(self, run_id, chunk_id):
        pending = self._pending.get(run_id)
        if not pending or chunk_id not in pending:
            return
        pending.remove(chunk_id)
        self._send_event("playback.chunk.completed", run_id=run_id,
                         turn_id=self._turns[run_id], chunk_id=chunk_id)
        self._finish_playback(run_id)

    def _finish_playback(self, run_id):
        if run_id in self._done and not self._pending.get(run_id):
            self._done.remove(run_id)
            self._pending.pop(run_id, None)
            self._send_event("playback.completed", run_id=run_id, turn_id=self._turns.pop(run_id))

    def playback_stopped(self, run_id, played_ms):
        self._pending.pop(run_id, None)
        self._send_event("playback.stopped", run_id=run_id, turn_id=self._turns.pop(run_id),
                         played_audio_ms=played_ms)

    def _event(self, action, data):
        run_id = data.get("run_id")
        if action in ("input.transcript.done", "input.transcript.revised"):
            self.on_question(data["text"], data.get("turn"), action.endswith("revised"))
        elif action == "output.transcript.done":
            self._answers[run_id] = data["text"]
        elif action == "response.ended":
            text = self._answers.pop(run_id, None)
            if text and data.get("status", "completed") == "completed":
                self.on_answer(text, False)
        elif action == "response.interrupted":
            self._answers.pop(run_id, None)
            self.on_answer(data.get("text", ""), True)
        elif action == "response.audio.context":
            self._turns[run_id] = data["turn_id"]
            self._context = data
        elif action == "response.audio.done":
            self._turns[run_id] = data["turn_id"]
            self._done.add(run_id)
            self._finish_playback(run_id)
        elif action == "response.audio.stop":
            self._turns[run_id] = data["turn_id"]
            self._done.discard(run_id)
            self.on_interrupt(run_id)
        else:
            self._session_event(action, data)

    def _session_event(self, action, data):
        if action == "session.closing":
            self.closing = True
            logger.info("服务端即将关闭连接，{}", data.get("reason", ""))
        elif action == "session.closed" and not self.closed:
            self.closed = True
            if "usage" in data and self.on_usage:
                self.on_usage(data["usage"])
        elif action == "error":
            error = data.get("error", data)
            raise ValueError(f"MOSS 请求失败，{error}")

    async def disconnect(self):
        if self.ws is None:
            return
        try:
            if not self.closed:
                async with asyncio.timeout(5):
                    if not self.closing:
                        await self.ws.send('{"action":"session.close"}')
                    while not self.closed:
                        message = await self.ws.recv()
                        if isinstance(message, str):
                            event = json.loads(message)
                            if event["action"] == "session.closed":
                                self._event("session.closed", event["data"])
        except (ConnectionClosed, OSError, TimeoutError):
            logger.bind(file_only=True).debug("连接结束，未收到用量回执")
        finally:
            await self.ws.close()
            self.ws = None
