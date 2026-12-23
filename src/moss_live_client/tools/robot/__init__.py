from ..core import TOOLS, Tool
from . import commands
from .robot import Robot

_robot: Robot | None = None


def init():
    global _robot
    _robot = Robot()
    TOOLS[commands.SUBMIT] = Tool(
        commands.SUBMIT,
        commands.submit_description(),
        commands.submit_parameters(),
        "sync",
        _robot.submit_command,
    )
    TOOLS[commands.CONTROL] = Tool(
        commands.CONTROL,
        commands.control_description(),
        commands.control_parameters(),
        "sync",
        _robot.control_command,
    )


def close():
    global _robot
    if _robot is None:
        return
    TOOLS.pop(commands.SUBMIT)
    TOOLS.pop(commands.CONTROL)
    _robot.close()
    _robot = None
