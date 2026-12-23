import asyncio
import unittest
from concurrent.futures import Future
from types import SimpleNamespace
from unittest.mock import Mock, patch

from moss_live_client.tools import core
from moss_live_client.tools.robot import Robot


class RobotTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        # 只替换 ROS2 通信端，工具注册、请求参数、响应和状态处理均走实际代码。
        with patch.object(Robot, "_start_ros"):
            core.init_tools(robot_enabled=True)
        self.addCleanup(core.close_tools)
        self.submit = core.TOOLS["submit_robot_command"]
        self.control = core.TOOLS["control_robot_command"]
        self.robot = self.submit.handler.__self__
        self.client = self.robot._client = Mock()
        self.client.srv_type.Request = SimpleNamespace

    def reply(self, accepted=True, execution_id="route-task", code="", message="已受理"):
        pending = Future()
        pending.set_result(
            SimpleNamespace(
                accepted=accepted, execution_id=execution_id, code=code, message=message
            )
        )
        self.client.call_async.return_value = pending

    async def test_acceptance_and_control(self):
        self.assertIs(self.robot, self.control.handler.__self__)
        self.assertEqual(
            (self.submit.execution_mode, self.control.execution_mode), ("sync", "sync")
        )
        self.reply()
        result = await self.submit.execute({"intent": "start_route", "target_id": "route_001"})
        self.assertEqual(result, {"accepted": True, "code": "", "message": "已受理"})
        request = self.client.call_async.call_args.args[0]
        self.assertTrue(request.command_id)
        self.assertEqual((request.intent, request.target_id), ("start_route", "route_001"))

        self.reply(False, "", "busy", "正在执行路线")
        result = await self.submit.execute({"intent": "play_script", "target_id": "script_001"})
        self.assertFalse(result["accepted"])
        self.reply(execution_id="other")
        for intent in ("pause_execution", "resume_execution", "stop"):
            if intent == "stop":
                self.reply(False, "", "invalid", "拒绝停止")
            result = await self.control.execute({"intent": intent})
            request = self.client.call_async.call_args.args[0]
            self.assertEqual(
                (request.command_id, request.intent, request.target_id), ("", intent, "route-task")
            )
        self.assertEqual(result, {"accepted": False, "code": "invalid", "message": "拒绝停止"})
        self.assertEqual(self.client.call_async.call_count, 5)

    async def test_invalid_commands_and_missing_execution(self):
        with self.assertRaises(ValueError):
            await self.submit.execute({"intent": "play_script", "target_id": "nurse_station"})
        with self.assertRaises(ValueError):
            await self.control.execute({"intent": "start_route"})
        self.assertEqual(await self.control.execute({"intent": "stop"}), "当前没有正在执行的任务")
        self.client.call_async.assert_not_called()

    async def test_terminal_states(self):
        for state, announce in (("succeeded", True), ("failed", True), ("canceled", False)):
            self.reply()
            await self.submit.execute({"intent": "start_route", "target_id": "route_001"})
            msg = SimpleNamespace(
                execution_id="other",
                execution_state=state,
                should_announce=announce,
                announcement="原文 OK",
            )
            with patch.object(core, "on_notify") as notify:
                self.robot._on_state(msg)
                msg.execution_id = "route-task"
                msg.execution_state = "paused"
                self.robot._on_state(msg)
                notify.assert_not_called()
                msg.execution_state = state
                self.robot._on_state(msg)
                msg.should_announce = True
                self.robot._on_state(msg)
                if announce:
                    notify.assert_called_once_with("原文 OK")
                else:
                    notify.assert_not_called()
            self.assertEqual(
                await self.control.execute({"intent": "stop"}), "当前没有正在执行的任务"
            )

    async def test_unavailable_and_timeout(self):
        args = {"intent": "navigate_to_location", "target_id": "nurse_station"}
        self.client.service_is_ready.return_value = False
        with self.assertRaisesRegex(RuntimeError, "尚未就绪"):
            await self.submit.execute(args)
        self.client.call_async.assert_not_called()
        self.client.service_is_ready.return_value = True
        pending = self.client.call_async.return_value = Future()
        with (
            patch("asyncio.wait_for", side_effect=asyncio.TimeoutError) as wait,
            self.assertRaisesRegex(TimeoutError, "10 秒"),
        ):
            await self.submit.execute(args)
        self.assertEqual(wait.call_args.kwargs["timeout"], 10)
        self.client.remove_pending_request.assert_called_once_with(pending)
        self.client.call_async.assert_called_once()
