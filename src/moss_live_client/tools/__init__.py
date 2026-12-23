from .tools import Tool, execute

__all__ = ["TOOLS", "Tool", "execute", "init_tools", "close_tools"]

# 自定义工具放在本目录，导入后以工具名为键注册到这里。
TOOLS: dict[str, Tool] = {}


def init_tools():
    """启动时初始化需要资源的工具，并注册到 TOOLS。"""
    pass


def close_tools():
    """退出时释放工具占用的资源。"""
    pass
