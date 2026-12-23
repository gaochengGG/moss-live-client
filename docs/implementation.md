# MOSS-Live 终端客户端初版开发计划

按[需求](requirements.md)、[架构](architecture.md)和[类设计](class-design.md)分阶段实现。各阶段可借鉴的源码见[实现参考](implementation-references.md)。

## 项目结构

下图列出计划中的主要文件。各 Python 包均包含 `__init__.py`。

```text
moss-live-client/
├── docs/
├── src/moss_live_client/
│   ├── __main__.py       程序入口
│   ├── app.py            App 与跨模块协调
│   ├── config.py         配置数据类、读取与校验
│   ├── logger.py         统一配置 Loguru
│   ├── tools/            自定义工具所在目录
│   │   ├── __init__.py   按名称注册工具
│   │   └── tools.py      Tool 定义与本地执行
│   ├── audio/
│   │   ├── microphone.py 麦克风采集
│   │   ├── speaker.py    播放队列、打断与进度反馈
│   │   └── chunk.py      AudioChunk
│   ├── video/
│   │   ├── camera.py     Video 采集与编码协调
│   │   └── encoder.py    VideoEncoder
│   └── moss/
│       ├── client.py     MossClient 连接与消息处理
│       ├── protocol.py   协议消息构造与解析
│       └── media.py      音视频二进制封装与解析
├── config.json           示例配置
├── config.local.json     唯一运行配置
├── logs/                 运行日志
├── pyproject.toml
├── uv.lock
├── .gitignore            排除 config.local.json 和 logs/
└── README.md
```

## 技术选型

| 用途 | 选型 |
| --- | --- |
| 运行环境 | Python 3.12，使用 uv 管理环境与依赖。 |
| 通信与并发 | `websockets` + `asyncio`，阻塞式设备操作按需使用 `threading`。 |
| 音频 | `sounddevice`（PortAudio），单声道 PCM16，采集 16 kHz、播放 48 kHz。 |
| 视频 | `opencv-python-headless` 采集，PyAV（`av`）按协商参数编码 VP8。 |
| 配置与协议 | 标准库 `json`、`dataclasses`、`struct`。 |
| 日志 | Loguru，所有模块共用一个 logger。 |

## 日志约定

日志等级和输出位置独立。默认同时输出到终端和文件，标记 `file_only=True` 的记录只写文件。

| 等级 | 终端和文件 | 仅文件 |
| --- | --- | --- |
| DEBUG | — | 设备参数、会话配置与回执、关键协议事件 |
| INFO | 启停、设备就绪、连接变化、待机与唤醒、打断、最终问答、工具调用详情、单次连接用量 | — |
| WARNING | 网络异常、设备掉线 | — |
| ERROR | 配置、认证等错误摘要 | 异常堆栈 |

- 终端显示时分秒、等级或角色、内容，用颜色区分等级和角色。文件记录日期、毫秒级时间、等级、文件名、行号和内容。
- 文件异步写入 `logs/YYYY-MM-DD.log`，同日重启追加，每天零点轮转，保留 7 天，不压缩。策略集中在 `logger.py`，不增加用户配置项。
- 不记录 API Key 等敏感信息、音视频二进制数据、逐块收发与播放回执、逐字字幕。

## 编码顺序

每阶段只实现当前需要的部分。按下表验证通过后，每阶段提交一次，提交说明使用中文。

| 阶段 | 实现与验证目标 |
| --- | --- |
| 1. 项目基础 | 初始化 uv 项目、日志、配置和数据类。验证配置校验、错误退出、终端与文件输出。 |
| 2. MOSS 通信 | 建立连接，按顺序配置会话、检查回执并正常关闭。 |
| 3. 语音对话 | 接入麦克风、扬声器、播放回执和终端问答，跑通连续多轮语音对话。 |
| 4. 持续交互 | 验证插话与已听文字、待机唤醒、用量回执、重连与会话恢复、音频设备异常处理。 |
| 5. 视频输入 | 验证摄像头采集、编码协商、音视频时间戳和待机暂停上传。关闭视频或摄像头掉线时仍可通话。 |
| 6. 工具调用 | 用临时工具验证注册、执行、结果回传、异步查询修改与取消、终端展示。正式工具集合保持为空。 |
