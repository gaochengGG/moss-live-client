import asyncio
import json
import threading
import unittest
from unittest.mock import AsyncMock, Mock, patch

from moss_live_client.app import App
from moss_live_client.config import AudioConfig, Config, MossConfig, VideoConfig
from moss_live_client.moss.protocol import tool_definition
from moss_live_client.tools.core import TOOLS, Tool, notify


class ToolTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.handler = AsyncMock(return_value={"result": 1})
        self.tool = Tool("query", "查询", {"type": "object"}, "async_query", self.handler)
        registry = patch.dict(TOOLS, query=self.tool)
        registry.start()
        self.addCleanup(registry.stop)
        self.app = App(Config(MossConfig(), AudioConfig(), VideoConfig()))
        self.client = self.app.client
        self.client._outbox = asyncio.Queue()
        self.call = {
            "type": "function_call",
            "name": "query",
            "call_id": "first",
            "task_id": "task",
            "revision": 1,
            "arguments": '{"value": 1}',
        }

    def receive(self):
        return json.loads(self.client._outbox.get_nowait())

    async def test_notify_from_worker_thread(self):
        self.app.mic = Mock()
        self.app.speaker = Mock()

        async def connection():
            worker = threading.Thread(target=notify, args=("任务完成",))
            worker.start()
            worker.join()
            # 工作线程只提交回调，等事件循环恢复后才写入发送队列。
            self.assertTrue(self.client._outbox.empty())
            await asyncio.sleep(0)
            self.assertEqual(
                self.receive(),
                {
                    "action": "response.create",
                    "response": {"speech": "任务完成", "interrupt": False},
                },
            )
            raise asyncio.CancelledError

        with patch.object(self.app, "_call", connection), self.assertRaises(asyncio.CancelledError):
            await self.app.run()

        notify("退出后不再播报")
        await asyncio.sleep(0)
        self.assertTrue(self.client._outbox.empty())

    async def test_once_and_ack(self):
        registration = tool_definition(self.tool)
        self.assertTrue(registration["read_only"])
        self.assertNotIn("handler", registration)
        self.client._event("response.function_call_arguments.done", self.call)
        self.client._event("response.done", {"response": {"output": [self.call]}})
        await asyncio.sleep(0)
        self.handler.assert_awaited_once_with(value=1)
        result = self.receive()
        self.assertEqual(json.loads(result["item"]["output"]), {"result": 1})
        self.assertTrue(self.client._outbox.empty())
        self.client._event("conversation.item.created", result)
        self.client._event("conversation.item.created", result)
        self.assertEqual(
            self.receive(), {"action": "response.create", "response": {"call_ids": ["first"]}}
        )
        self.assertTrue(self.client._outbox.empty())

    async def test_failure_is_returned(self):
        self.tool.execution_mode = "sync"
        self.assertNotIn("read_only", tool_definition(self.tool))
        self.handler.side_effect = ValueError("无效参数")
        self.client._event("response.function_call_arguments.done", self.call)
        await asyncio.sleep(0)
        self.assertIn("无效参数", self.receive()["item"]["output"])
        self.handler.assert_awaited_once()

    async def test_revision_discards_late_result(self):
        async def query(value):
            if value == 1:
                try:
                    await asyncio.Event().wait()
                except asyncio.CancelledError:
                    return "旧结果"
            return "新结果"

        self.tool.handler = query
        self.client._event("response.function_call_arguments.done", self.call)
        await asyncio.sleep(0)
        revised = dict(self.call, call_id="second", revision=2, arguments='{"value": 2}')
        self.client._event("response.function_call_arguments.done", revised)
        await asyncio.sleep(0)
        result = self.receive()
        self.assertEqual(result["item"]["output"], "新结果")
        self.client._event("response.function_call.cancel_requested", revised)
        self.client._event("conversation.item.created", result)
        self.assertTrue(self.client._outbox.empty())

    async def test_cancel_before_result(self):
        self.client._event("response.function_call_arguments.done", self.call)
        self.client._event("response.function_call.cancel_requested", self.call)
        await asyncio.sleep(0)
        self.handler.assert_not_called()
        self.assertTrue(self.client._outbox.empty())

    async def test_disconnect_discards_previous_tool(self):
        self.app.mic = Mock(active=True)
        self.app.speaker = Mock(active=True)
        self.client.connect = AsyncMock()
        self.client.disconnect = AsyncMock()

        async def wait_for_cancel(**kwargs):
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                return "旧连接的结果"

        async def connection():
            self.client._event("response.function_call_arguments.done", self.call)
            await asyncio.sleep(0)
            raise ConnectionError

        self.tool.handler = wait_for_cancel
        self.client.run = connection
        with self.assertRaises(ConnectionError):
            await self.app._call()
        await asyncio.sleep(0)
        self.assertFalse(self.app._calls)
        self.assertTrue(self.client._outbox.empty())
