from ..config import MossConfig


def session_options(config: MossConfig) -> dict:
    options = {"idle_timeout_s": config.idle_timeout_s, "wake_policy": {"type": "speech"}}
    for key in ("persona", "instructions", "scenario", "reply_language"):
        value = getattr(config, key)
        if value is not None:
            options[key] = value
    return options


def media_options() -> dict:
    return {
        "input_audio": {"format": "pcm16"},
        "output_audio": {"format": "pcm16", "sample_rate": 48000},
        "playback": "client",
    }


def check_media(data: dict):
    for key, rate in (("input_audio", 16000), ("output_audio", 48000)):
        audio = data.get(key, {})
        if (audio.get("format", "pcm16") != "pcm16" or audio.get("sample_rate", rate) != rate
                or audio.get("channels", 1) != 1):
            raise ValueError(f"不支持的音频参数 {key} {audio}")
    if data.get("playback", "client") != "client":
        raise ValueError("未启用客户端播放回执")
