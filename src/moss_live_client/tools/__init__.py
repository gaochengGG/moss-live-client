from .tools import Tool, execute

__all__ = ["TOOLS", "Tool", "execute"]

# 自定义工具放在本目录，导入后以工具名为键注册到这里。
TOOLS: dict[str, Tool] = {}
