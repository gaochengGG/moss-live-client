import asyncio
import inspect
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal


@dataclass
class Tool:
    name: str
    description: str
    parameters: dict
    execution_mode: Literal["sync", "async_query"]
    handler: Callable


TOOLS: dict[str, Tool] = {}


async def execute(tool: Tool, arguments: dict):
    if inspect.iscoroutinefunction(tool.handler):
        return await tool.handler(**arguments)
    return await asyncio.to_thread(tool.handler, **arguments)
