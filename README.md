# MOSS-Live 终端客户端

通过麦克风与 MOSS-Live 连续对话。终端显示最终问答、打断、工具调用和连接状态。视频默认关闭。

## 运行

支持 Python 3.10 和 3.12，使用 uv 管理依赖。Linux 需要 PortAudio，Ubuntu 可安装 `libportaudio2`。在项目根目录执行以下命令。

```bash
uv sync --locked --python 3.12
cp -n config.json config.local.json
```

使用 Ubuntu 22.04 的系统 Python 3.10 时，将第一条命令换成 `uv sync --locked --python /usr/bin/python3`。

在 `config.local.json` 中填写 `moss.api_key` 后启动。

```bash
uv run --locked python -m moss_live_client
```

开口唤醒，按 `Ctrl+C` 挂断。软件回声消除默认关闭，建议使用耳机或按下文启用。麦克风在待机时仍持续上传音频。通话和待机会产生用量，挂断时如收到用量回执会显示在终端。

## 配置

只读取当前目录的 `config.local.json`，修改后重启生效。示例见 [config.json](config.json)。

- `audio.microphone` 和 `audio.speaker` 默认为系统默认设备。可使用 `uv run python -m sounddevice` 查看设备编号和名称，指定后不可用时会等待恢复。
- 将 `video.enabled` 设为 `true` 可上传摄像头画面。`camera` 默认为 0，也可指定其他编号或设备路径。宽高和帧率受设备与服务端协商结果限制。
- `moss.idle_timeout_s` 默认 30 秒，可设为 5～60 秒或 0。0 关闭空闲自动待机。待机时暂停上传画面，重新开口后恢复。
- 音色 ID `voice_name`、语速 `speed`、增益 `volume_db`、语言 `reply_language` 和接话场景 `scenario` 的格式见 [MOSS-Live API](https://platform.moss.cn/docs/reference/moss-live/)。

日志写入 `logs/`，按天轮转、保留 7 天。日志包含对话、工具参数和返回内容，请妥善保管。密钥、运行配置和日志均不提交到仓库。

### 软件回声消除（可选）

Linux x64 和 ARM64 已附带 WebRTC AEC3。启用时需要 PulseAudio 或 PipeWire 的 PulseAudio 兼容服务，以及 `parec`（Ubuntu 可安装 `pulseaudio-utils`）。将 `config.local.json` 中的 `audio.aec.enabled` 设为 `true`。

默认监听系统默认输出。使用其他扬声器时，运行 `pactl list short sources`，将对应的监视源名称填入 `audio.aec.monitor`。请确认播放经过该输出。延迟估计 `audio.aec.delay_ms` 默认为 100 毫秒。

回声消除不可用时会提示并继续上传原始麦克风音频，外放可能导致误识别。详见[回声消除说明](docs/specs/002-echo-cancellation.md)。

### 提示词与人设

在 `config.local.json` 的 `moss.prompts` 中设置助手人设和回答要求。多行内容用 `\n` 分隔。下面只展示相关配置。

```json
{
  "moss": {
    "prompts": {
      "persona": {
        "name": "小麦",
        "prompt": "你是一名耐心的科学讲解员。"
      },
      "instructions": "先用一句话回答问题。\n需要解释时，举一个日常生活中的例子。"
    }
  }
}
```

复制示例后会使用“小麦”人设和上面的回答要求。可单独修改 `persona` 或 `instructions`，将任一字段设为 `null` 或省略该字段即可沿用服务端默认行为。

## 机器人控制（可选）

默认关闭。以 Ubuntu 22.04 和 ROS 2 Humble 为例，在项目根目录用系统 Python 编译接口包。首次使用或接口变更后再编译。

```bash
source /opt/ros/humble/setup.bash
colcon build --base-paths src/moss_live_client/tools/robot/interfaces \
  --cmake-args -DPython3_EXECUTABLE=/usr/bin/python3 -DPYTHON_EXECUTABLE=/usr/bin/python3
```

将 `config.local.json` 中的 `robot.enabled` 设为 `true`。每次打开新终端时加载 ROS 2 和接口包，再启动客户端。

```bash
source /opt/ros/humble/setup.bash
source install/local_setup.bash
uv run --locked --python /usr/bin/python3 python -m moss_live_client
```

可说“执行路线 001”“暂停”“继续”。受理成功只表示请求已提交。当前 `robotbase` 会拒绝带执行 ID 的停止请求。详见[机器人控制说明](docs/specs/001-robot-control.md)。

## 接入工具

自定义工具放在 [tools/](src/moss_live_client/tools/) 下。工具模块可用 `from .core import Tool` 导入工具类。在 [tools/core.py](src/moss_live_client/tools/core.py) 的 `init_tools()` 中导入工具实例，以工具名为键加入 `TOOLS`。需要释放的资源在 `close_tools()` 中关闭。默认工具表为空。

参数定义使用 JSON Schema。工具函数以关键字参数接收输入，自行校验业务参数，返回字符串或可序列化为 JSON 的结果。

支持 `sync` 和只读的 `async_query`。两种模式均可使用普通函数或协程函数。普通函数在线程中执行，取消请求无法强制停止正在运行的线程，客户端会丢弃失效结果。

工具模块可用 `from .core import notify` 导入公共函数，调用 `notify("任务已完成")` 请求原文播报。工作线程也可以调用。播报会等待当前回答结束，独立于工具结果回传。断线期间的通知不会补发。

## 测试与设计

```bash
uv run --locked python -m unittest discover -s tests
```

测试使用模拟会话和合成媒体，无需密钥或真实设备。设计见[需求](docs/requirements.md)、[架构](docs/architecture.md)、[类设计](docs/class-design.md)、[实现参考](docs/implementation-references.md)和[开发计划](docs/implementation.md)。
