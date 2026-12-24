import json
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class MossConfig:
    api_key: str = field(default="", repr=False)
    model: str = "moss-live-1.1"
    voice_name: str | None = None
    speed: float | None = None
    volume_db: float | None = None
    reply_language: str | None = None
    persona: dict | None = None
    instructions: str | None = None
    scenario: str | dict | None = None
    idle_timeout_s: float = 30


@dataclass
class AECConfig:
    enabled: bool = False
    monitor: str | None = None
    delay_ms: int = 100


@dataclass
class AudioConfig:
    microphone: str | int | None = None
    speaker: str | int | None = None
    aec: AECConfig = field(default_factory=AECConfig)


@dataclass
class VideoConfig:
    enabled: bool = False
    camera: int | str = 0
    width: int = 640
    height: int = 480
    fps: int = 10


@dataclass
class RobotConfig:
    enabled: bool = False


@dataclass
class Config:
    moss: MossConfig
    audio: AudioConfig
    video: VideoConfig
    robot: RobotConfig = field(default_factory=RobotConfig)


def load_config() -> Config:
    path = Path("config.local.json")
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ValueError(f"无法读取 {path}，请从 config.json 复制并填写配置") from exc
    if not isinstance(raw, dict) or raw.keys() - {"moss", "audio", "video", "robot"}:
        raise ValueError("顶层只允许 moss、audio、video 和 robot 四组配置")

    # prompts 只用于配置文件分组，会话仍分别发送 persona 和 instructions。
    moss_data = raw.get("moss", {})
    if not isinstance(moss_data, dict):
        raise ValueError("moss 应为对象")
    prompts = moss_data.pop("prompts", {})
    if not isinstance(prompts, dict) or prompts.keys() - {"persona", "instructions"}:
        raise ValueError("moss.prompts 应为只包含 persona 和 instructions 的对象")
    try:
        moss = MossConfig(**moss_data, **prompts)
        audio_data = raw.get("audio", {})
        if not isinstance(audio_data, dict):
            raise TypeError("audio 应为对象")
        aec = AECConfig(**audio_data.pop("aec", {}))
        audio = AudioConfig(**audio_data, aec=aec)
        video = VideoConfig(**raw.get("video", {}))
        robot = RobotConfig(**raw.get("robot", {}))
    except TypeError as exc:
        raise ValueError(f"配置字段错误，{exc}") from exc

    if not isinstance(moss.api_key, str) or not moss.api_key.strip():
        raise ValueError("请在 config.local.json 填写 moss.api_key")
    moss.api_key = moss.api_key.strip()
    if not isinstance(moss.model, str) or not moss.model.strip():
        raise ValueError("moss.model 必须是非空字符串")
    for key in ("voice_name", "reply_language"):
        value = getattr(moss, key)
        if value is not None and not isinstance(value, str):
            raise ValueError(f"moss.{key} 应为字符串")
    if moss.persona is not None and not isinstance(moss.persona, dict):
        raise ValueError("moss.prompts.persona 应为对象")
    if moss.instructions is not None and not isinstance(moss.instructions, str):
        raise ValueError("moss.prompts.instructions 应为字符串")
    if moss.scenario is not None and not isinstance(moss.scenario, (str, dict)):
        raise ValueError("moss.scenario 应为字符串或对象")
    for key, low, high in (("speed", 0.5, 1.5), ("volume_db", -20, 16)):
        value = getattr(moss, key)
        if value is not None and (type(value) not in (int, float) or not low <= value <= high):
            raise ValueError(f"moss.{key} 范围为 {low} 到 {high}")
    idle = moss.idle_timeout_s
    if type(idle) not in (float, int) or not (idle == 0 or 5 <= idle <= 60):
        raise ValueError("moss.idle_timeout_s 应为 0 或 5 到 60 秒")

    for name, device in (("microphone", audio.microphone), ("speaker", audio.speaker)):
        if device is not None:
            check_device(f"audio.{name}", device)
    if type(aec.enabled) is not bool:
        raise ValueError("audio.aec.enabled 应为布尔值")
    if aec.monitor is not None and (not isinstance(aec.monitor, str) or not aec.monitor.strip()):
        raise ValueError("audio.aec.monitor 应为监视源名称或 null")
    if type(aec.delay_ms) is not int or aec.delay_ms < 0:
        raise ValueError("audio.aec.delay_ms 应为非负整数")
    check_device("video.camera", video.camera)
    if type(video.enabled) is not bool:
        raise ValueError("video.enabled 应为布尔值")
    if any(type(size) is not int or size <= 0 for size in (video.width, video.height)):
        raise ValueError("视频宽高必须为正整数")
    if type(video.fps) is not int or not 1 <= video.fps <= 30:
        raise ValueError("video.fps 应为 1 到 30 的整数")
    if type(robot.enabled) is not bool:
        raise ValueError("robot.enabled 应为布尔值")
    return Config(moss, audio, video, robot)


def check_device(name, value):
    if isinstance(value, str) and value.strip():
        return
    if type(value) is int and value >= 0:
        return
    raise ValueError(f"{name} 应为非负设备编号或设备名称")
