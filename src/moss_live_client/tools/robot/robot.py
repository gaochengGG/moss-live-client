import asyncio
import threading
import time

from ..core import notify
from . import commands


class Robot:
    """两个工具共用一个 ROS2 客户端，只记录已受理任务的执行 ID。"""

    def __init__(self):
        self._loop = asyncio.get_running_loop()
        self._execution_id = ""
        self._context = self._node = self._executor = self._thread = None
        try:
            self._start_ros()
        except Exception as exc:
            self.close()
            raise RuntimeError(
                f"机器人初始化失败，请检查 ROS2 环境和 robot_runtime_ros2_interfaces 接口包，{exc}"
            ) from exc

    def _start_ros(self):
        # 未启用机器人时，客户端无需安装 ROS2。
        import rclpy
        from rclpy.context import Context
        from rclpy.executors import SingleThreadedExecutor
        from rclpy.node import Node
        from robot_runtime_ros2_interfaces.msg import RuntimeState
        from robot_runtime_ros2_interfaces.srv import SubmitCommand

        self._context = Context()
        rclpy.init(args=["--ros-args", "--disable-external-lib-logs"], context=self._context)
        self._node = Node("moss_live_client", context=self._context)
        self._client = self._node.create_client(SubmitCommand, "/runtime/submit_command")
        self._node.create_subscription(
            RuntimeState,
            "/runtime/state",
            lambda msg: self._loop.call_soon_threadsafe(self._on_state, msg),
            10,
        )
        self._executor = SingleThreadedExecutor(context=self._context)
        self._executor.add_node(self._node)
        self._thread = threading.Thread(target=self._executor.spin, name="moss-ros2")
        self._thread.start()

    async def submit_command(self, intent: str, target_id: str):
        commands.validate_command(intent, target_id)
        return await self._send(str(time.time_ns() // 1_000_000), intent, target_id)

    async def control_command(self, intent: str):
        commands.validate_control(intent)
        if not self._execution_id:
            return "当前没有正在执行的任务"
        return await self._send("", intent, self._execution_id)

    async def _send(self, command_id: str, intent: str, target_id: str):
        if not self._client.service_is_ready():
            raise RuntimeError("机器人服务 /runtime/submit_command 尚未就绪")
        request = self._client.srv_type.Request(
            command_id=command_id, intent=intent, target_id=target_id
        )
        pending = self._client.call_async(request)
        result = self._loop.create_future()

        # 响应和状态都转回同一个事件循环处理，避免两个线程同时修改执行 ID。
        def on_response(future):
            if result.done():
                return
            if error := future.exception():
                result.set_exception(error)
                return
            response = future.result()
            if command_id and response.accepted:
                self._execution_id = response.execution_id
            result.set_result(
                {
                    "accepted": response.accepted,
                    "code": response.code,
                    "message": response.message,
                }
            )

        pending.add_done_callback(
            lambda future: self._loop.call_soon_threadsafe(on_response, future)
        )
        try:
            return await asyncio.wait_for(result, timeout=10)
        except asyncio.TimeoutError as exc:
            raise TimeoutError("机器人服务在 10 秒内未返回受理结果") from exc
        finally:
            if not pending.done():
                self._client.remove_pending_request(pending)

    def _on_state(self, msg):
        if not self._execution_id or msg.execution_id != self._execution_id:
            return
        if msg.execution_state in ("succeeded", "failed", "canceled"):
            self._execution_id = ""
            if msg.should_announce:
                notify(msg.announcement)

    def close(self):
        if self._executor is not None:
            self._executor.shutdown()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join()
        if self._node is not None:
            self._node.destroy_node()
        if self._context is not None and self._context.ok():
            self._context.shutdown()
