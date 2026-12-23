import asyncio
import json
from urllib.parse import urlencode

from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed, InvalidStatus

from ..config import MossConfig
from ..logger import logger
from . import protocol

ENDPOINT = "wss://api.mosi.cn/v1/realtime"


class MossClient:
    def __init__(self, config: MossConfig):
        self.config = config
        self.session_id = None
        self.ws = None
        self.on_usage = None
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

    def _event(self, action, data):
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
