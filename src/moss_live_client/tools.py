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
