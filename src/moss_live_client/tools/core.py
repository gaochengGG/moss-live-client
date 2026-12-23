import asyncio
import inspect
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal


@dataclass
class Tool:
    """注册时向 MOSS 提交工具描述，handler 只在本地执行。"""

    name: str
    description: str
    parameters: dict
    execution_mode: Literal["sync", "async_query"]
    handler: Callable

    async def execute(self, arguments: dict):
        # execution_mode 决定服务端是否等待结果。本地只按函数类型选择执行方式。
        if inspect.iscoroutinefunction(self.handler):
            return await self.handler(**arguments)
        # 普通函数可能阻塞，放到工作线程，避免卡住音视频收发。
        return await asyncio.to_thread(self.handler, **arguments)


# 自定义工具以工具名为键注册到这里。
TOOLS: dict[str, Tool] = {}
on_notify: Callable[[str], None] | None = None


def init_tools(*, robot_enabled: bool = False):
    """启动时初始化需要资源的工具，并注册到 TOOLS。"""
    if robot_enabled:
        from . import robot

        robot.init()


def close_tools():
    """退出时释放工具占用的资源。"""
    from . import robot

    robot.close()


def notify(text: str) -> None:
    """请求播报一段文本，无需关联某次工具调用。"""
    callback = on_notify
    if callback is not None:
        callback(text)
