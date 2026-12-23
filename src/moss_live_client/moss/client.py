import asyncio
import json
from urllib.parse import urlencode

from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed, InvalidMessage, InvalidStatus

from ..config import MossConfig
from ..logger import logger
from . import media, protocol

ENDPOINT = "wss://api.mosi.cn/v1/realtime"


class MossClient:
    """处理单次 WebSocket 连接的协议和媒体收发，重连时复用已绑定的回调。"""

    def __init__(self, config: MossConfig, video=None, tools=()):
        self.config = config
        self.tools = tools
        self.on_tool = self.on_cancel = None
        self.video = video
        self.session_id = None
        self.ws = None
        self.on_usage = self.on_standby = None
        self.on_question = self.on_answer = None
        self.on_audio = self.on_interrupt = None
        self._outbox = None
        self._reset_connection()

    def _reset_connection(self):
        # 会话上下文由服务端维护。保留 session_id，清空旧连接的媒体和调用记录。
        self._samples = 0
        self.video_stream = None
        self._video_open = False
        self._context = None
        self._turns = {}
        self._pending = {}
        self._done = set()
        self._answers = {}
        self._seen_calls = set()
        self._queries = {}
        self._awaiting_ack = set()
        self.closing = False
        self.closed = False

    async def connect(self):
        self._reset_connection()
        url = ENDPOINT + "?" + urlencode({"model": self.config.model})
        try:
            self.ws = await connect(
                url, additional_headers={"Authorization": f"Bearer {self.config.api_key}"}
            )
        except InvalidMessage as exc:
            if isinstance(exc.__cause__, EOFError):
                raise ConnectionError("WebSocket 握手期间连接中断") from exc
            raise
        except InvalidStatus as exc:
            status = exc.response.status_code
            if 400 <= status < 500 and status not in (408, 429):
                reason = {401: "认证失败", 402: "余额不足", 403: "无访问权限"}
                raise ValueError(f"HTTP {status} {reason.get(status, '请检查模型和配置')}") from exc
            raise ConnectionError(f"握手失败 HTTP {status}") from exc

        data = await self._request("attach_session", "session_attached", session_id=self.session_id)
        if self.session_id and self.session_id == data["session_id"]:
            logger.info("原会话已恢复")
        self.session_id = data["session_id"]
        config = self.config
        if config.voice_name:
            voice = await self._request(
                "change_voice", "voice_changed", voice_name=config.voice_name
            )
            if voice.get("name") != config.voice_name:
                raise ValueError("音色回执与配置不一致")
        session = protocol.session_options(config, self.tools)
        await self._request("session.update", "session.updated", session=session)
        options = protocol.media_options(self.video)
        if self.video:
            await self.ws.send('{"action":"media.mode","binary_protocol":"tagged-v1"}')
        negotiated = await self._request("media.configure", "media.configured", **options)
        protocol.check_media(negotiated)
        if self.video:
            stream = negotiated.get("video", {}).get("stream") or {}
            if stream.get("codec") == "vp8":
                self.video_stream = stream
            else:
                logger.warning("服务端未协商到 VP8，继续语音通话")
        output = {
            k: getattr(config, k) for k in ("speed", "volume_db") if getattr(config, k) is not None
        }
        if output:
            await self._request("media.output.configure", "media.output.configured", **output)
        logger.info("MOSS 会话已就绪")

    async def _request(self, action, expected, **params):
        """初始化时逐项等待配置回执，同时处理期间到达的待机等事件。"""
        logger.bind(file_only=True).debug("发送 {} {}", action, params)
        await self.ws.send(json.dumps({"action": action, **params}))
        # 超时覆盖整个等待过程，收到其他事件时不重新计时。
        return await asyncio.wait_for(self._wait_for_reply(action, expected), timeout=15)

    async def _wait_for_reply(self, action, expected):
        while not self.closed:
            event = json.loads(await self.ws.recv())
            name, data = event["action"], event.get("data") or {}
            if name == expected:
                logger.bind(file_only=True).debug("收到 {} {}", name, data)
                if data.get("error"):
                    raise ValueError(f"{action} 配置失败，{data['error']}")
                return data
            if name == "error":
                self._error(data, action)
            else:
                self._event(name, data)
        raise ConnectionError("配置期间连接结束")

    async def run(self):
        await self.ws.send('{"action":"mic_state","enabled":true}')
        # 本次连接共用一个发送队列，保证媒体和控制消息按入队顺序发送。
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
                # response.audio.context 只描述紧随其后的一个 PCM 片段。
                chunk = media.audio_chunk(self._context, message)
                self._context = None
                self._pending.setdefault(chunk.response_id, set()).add(chunk.chunk_id)
                self.on_audio(chunk)
            else:
                event = json.loads(message)
                self._event(event["action"], event.get("data") or {})

    def send_audio(self, pcm):
        if self._outbox is not None and not self.closing:
            # tagged-v1 对整条连接生效，暂停视频时音频仍需带 0x00 前缀。
            self._outbox.put_nowait(b"\x00" + pcm if self.video else pcm)
            self._samples += len(pcm) // 2

    def audio_samples(self):
        return self._samples

    def send_video(self, payload, timestamp, keyframe):
        if self._outbox is None or self.closing or not self.video_stream:
            return
        if not self._video_open:
            if not keyframe:
                return
            self._send_event("video.state", source="camera", enabled=True)
            self._video_open = True
        self._outbox.put_nowait(media.video_frame(payload, timestamp, keyframe))

    def close_video(self):
        if self._video_open:
            self._send_event("video.state", source="camera", enabled=False)
            self._video_open = False

    def _send_event(self, action, **data):
        if self._outbox is not None and not self.closing:
            self._outbox.put_nowait(json.dumps({"action": action, **data}))

    def chunk_completed(self, run_id, chunk_id):
        pending = self._pending.get(run_id)
        if not pending or chunk_id not in pending:
            return
        pending.remove(chunk_id)
        self._send_event(
            "playback.chunk.completed",
            run_id=run_id,
            turn_id=self._turns[run_id],
            chunk_id=chunk_id,
        )
        self._finish_playback(run_id)

    def _finish_playback(self, run_id):
        # 服务端发完音频和本地播完最后一块的先后顺序不固定，两者都完成才回执。
        if run_id in self._done and not self._pending.get(run_id):
            self._done.remove(run_id)
            self._pending.pop(run_id, None)
            self._send_event("playback.completed", run_id=run_id, turn_id=self._turns.pop(run_id))

    def playback_stopped(self, run_id, played_ms):
        self._pending.pop(run_id, None)
        self._send_event(
            "playback.stopped",
            run_id=run_id,
            turn_id=self._turns.pop(run_id),
            played_audio_ms=played_ms,
        )

    def _tool_call(self, data):
        # 参数完成事件和 response.done 汇总可能包含同一次调用。
        call_id = data["call_id"]
        if call_id in self._seen_calls:
            return
        self._seen_calls.add(call_id)
        task_id = data.get("task_id")
        if task_id:
            # 异步查询改参后沿用 task_id，但会分配新的 call_id。
            revision = data["revision"]
            previous = self._queries.get(task_id)
            if previous:
                if revision <= previous[0]:
                    return
                self._cancel_call(previous[1])
            self._queries[task_id] = (revision, call_id)

        try:
            arguments = json.loads(data["arguments"])
            if not isinstance(arguments, dict):
                raise TypeError("参数应为对象")
        except (ValueError, TypeError, KeyError):
            logger.warning("工具 {} 参数无效，{}", data["name"], data.get("arguments"))
            self.tool_result(call_id, "工具调用失败，参数应为 JSON 对象")
            return
        self.on_tool(call_id, data["name"], arguments)

    def _cancel_call(self, call_id):
        self._seen_calls.add(call_id)
        self._awaiting_ack.discard(call_id)
        self.on_cancel(call_id)

    def speak(self, text: str):
        """按原文播报，不打断当前回答。"""
        self._send_event("response.create", response={"speech": text, "interrupt": False})

    def tool_result(self, call_id, output):
        self._awaiting_ack.add(call_id)
        self._send_event(
            "conversation.item.create",
            item={
                "type": "function_call_output",
                "call_id": call_id,
                "output": output,
            },
        )

    def _event(self, action, data):
        if action in (
            "response.audio.started",
            "response.audio.done",
            "response.audio.stop",
            "response.ended",
            "session.paused",
            "session.resumed",
        ):
            logger.bind(file_only=True).debug("收到 {} {}", action, data)
        run_id = data.get("run_id")
        if action in ("input.transcript.done", "input.transcript.revised"):
            self.on_question(data["text"], data.get("turn"), action.endswith("revised"))
        elif action == "output.transcript.done":
            # 完整文字可能先于播放结束到达。若随后被打断，只展示服务端确认的已听部分。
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
        elif action == "response.function_call_arguments.done":
            self._tool_call(data)
        elif action == "response.done":
            for item in data["response"]["output"]:
                if item["type"] == "function_call":
                    self._tool_call(item)
        elif action == "response.function_call.cancel_requested":
            self._cancel_call(data["call_id"])
        elif action == "conversation.item.created":
            # 服务端确认工具结果已写入会话后，才能请求模型续答。
            item = data["item"]
            call_id = item.get("call_id")
            if item["type"] == "function_call_output" and call_id in self._awaiting_ack:
                self._awaiting_ack.remove(call_id)
                self._send_event("response.create", response={"call_ids": [call_id]})
        else:
            self._session_event(action, data)

    def _session_event(self, action, data):
        if action in ("session.paused", "session.resumed"):
            if self.on_standby:
                self.on_standby(action == "session.paused")
        elif action == "session.closing":
            if data.get("reconnect") is False:
                self.session_id = None
            self.closing = True
            logger.info("服务端即将关闭连接，{}", data.get("reason", ""))
        elif action == "session.closed" and not self.closed:
            self.closed = True
            if "usage" in data and self.on_usage:
                self.on_usage(data["usage"])
        elif action == "error":
            self._error(data)

    def _error(self, data, request=None):
        error = data.get("error", data)
        if isinstance(error, str):
            error = {"message": error}
        code = error.get("code", "")
        detail = f"{code} {error.get('message', '')}".strip()
        missing_session = code in {
            "session_not_found",
            "session_expired",
            "invalid_session_id",
            "unknown_session",
        }
        if request == "attach_session" and self.session_id and missing_session:
            self.session_id = None
            raise ConnectionError(f"原会话无法恢复，将新建会话，{detail}")
        if code in {
            "server_error",
            "internal_error",
            "service_unavailable",
            "rate_limit_error",
            "rate_limit_exceeded",
            "concurrency_limit_exceeded",
        }:
            raise ConnectionError(detail)
        if request or code in {
            "authentication_error",
            "permission_error",
            "billing_error",
            "insufficient_credits",
            "invalid_session_option",
        }:
            raise ValueError(f"MOSS 请求失败，{detail}")
        logger.warning("MOSS 返回错误，{}", detail)

    async def _close_session(self):
        if not self.closing:
            await self.ws.send('{"action":"session.close"}')
        while not self.closed:
            message = await self.ws.recv()
            if isinstance(message, str):
                event = json.loads(message)
                if event["action"] == "session.closed":
                    self._event("session.closed", event["data"])

    async def disconnect(self):
        if self.ws is None:
            return
        try:
            if not self.closed:
                await asyncio.wait_for(self._close_session(), timeout=5)
        except (ConnectionClosed, OSError, asyncio.TimeoutError):
            logger.bind(file_only=True).debug("连接结束，未收到用量回执")
        finally:
            await self.ws.close()
            self.ws = None
            self._reset_connection()
