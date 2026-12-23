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


async def execute(tool: Tool, arguments: dict):
    # execution_mode 决定服务端是否等待结果。本地只按函数类型选择执行方式。
    if inspect.iscoroutinefunction(tool.handler):
        return await tool.handler(**arguments)
    # 普通函数可能阻塞，放到工作线程，避免卡住音视频收发。
    return await asyncio.to_thread(tool.handler, **arguments)
