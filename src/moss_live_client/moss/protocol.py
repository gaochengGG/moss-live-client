from ..config import MossConfig, VideoConfig
from ..tools.core import Tool


def tool_definition(tool: Tool) -> dict:
    if tool.execution_mode not in ("sync", "async_query"):
        raise ValueError(f"工具 {tool.name} 的执行模式不受支持")
    definition = {
        "type": "function",
        "name": tool.name,
        "description": tool.description,
        "parameters": tool.parameters,
        "execution_mode": tool.execution_mode,
    }
    if tool.execution_mode == "async_query":
        definition["read_only"] = True
    return definition


def session_options(config: MossConfig, tools=()) -> dict:
    options = {"idle_timeout_s": config.idle_timeout_s, "wake_policy": {"type": "speech"}}
    for key in ("persona", "instructions", "scenario", "reply_language"):
        value = getattr(config, key)
        if value is not None:
            options[key] = value
    if tools:
        options["tools"] = [tool_definition(tool) for tool in tools]
    return options


def media_options(video: VideoConfig | None) -> dict:
    options = {
        "input_audio": {"format": "pcm16"},
        "output_audio": {"format": "pcm16", "sample_rate": 48000},
        "playback": "client",
    }
    if video:
        options["video"] = {
            "stream": {
                "codecs": ["vp8"],
                "fps": video.fps,
                "max_long_side": min(1920, max(128, video.width, video.height)),
            }
        }
    return options


def check_media(data: dict):
    for key, rate in (("input_audio", 16000), ("output_audio", 48000)):
        audio = data.get(key, {})
        if (
            audio.get("format", "pcm16") != "pcm16"
            or audio.get("sample_rate", rate) != rate
            or audio.get("channels", 1) != 1
        ):
            raise ValueError(f"不支持的音频参数 {key} {audio}")
    if data.get("playback", "client") != "client":
        raise ValueError("未启用客户端播放回执")
