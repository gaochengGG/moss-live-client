# MOSS-Live 终端客户端初版类设计

初版包含 6 个功能类和 6 个数据类。功能范围见[初版需求](requirements.md)，模块协作见[架构设计](architecture.md)，文件划分与技术选型见[开发计划](implementation.md)。各类可借鉴的源码片段见[实现参考](implementation-references.md)。

## 功能类

实心菱形位于持有对象的一端。虚线表示通过 App 绑定的回调传递数据，发送方无需持有接收方对象。

```mermaid
classDiagram
    direction TB
    App *-- Microphone
    App *-- Speaker
    App *-- MossClient
    App *-- Video
    Video *-- VideoEncoder
    Microphone ..> MossClient : 麦克风音频
    Video ..> MossClient : 编码后的视频帧
    MossClient ..> Speaker : AudioChunk
    Speaker ..> MossClient : 播放进度
```

| 类 | 职责 | 主要对外操作 |
| --- | --- | --- |
| `App` | 分发配置、组装对象、绑定回调，协调设备、工具调用和重连，通过共用 logger 输出问答、工具调用和用量。 | 启动、运行、退出 |
| `Microphone` | 管理麦克风，按传入的采集参数持续输出音频。 | `start`、`stop` |
| `Speaker` | 按传入的播放参数自动顺序播放队列中的音频，反馈片段播放完成和打断进度。 | `start`、`enqueue`、`interrupt`、`stop` |
| `Video` | 采集摄像头画面，调用编码器，直接将编码结果交给 MossClient。 | `start`、`pause`、`resume`、`stop` |
| `VideoEncoder` | 按协商参数编码原始画面，由 Video 管理。 | `encode`、`close` |
| `MossClient` | 管理当前连接，处理 MOSS 协议、会话配置、工具注册和播放回执。 | 连接与断开、发送音视频、接收播放反馈、回传工具结果 |

## 数据类

| 类 | 内容 |
| --- | --- |
| `Config` | 汇总 `audio`、`video`、`moss` 三组配置。App 按需分发，配置读取和校验由普通函数完成。 |
| `AudioConfig` | 麦克风和扬声器的设备选择。采集与播放格式由 App 另行传入。 |
| `VideoConfig` | 视频开关、摄像头、分辨率、帧率。 |
| `MossConfig` | API Key、模型、音色、语速、音量、回复语言、人设、提示词、接话场景、待机时间。 |
| `AudioChunk` | PCM 音频 `audio`、回答标识 `response_id`、片段标识 `chunk_id`。 |
| `Tool` | 名称 `name`、描述 `description`、参数定义 `parameters`、执行模式 `execution_mode`、本地执行函数 `handler`。 |

## 协作约定

- **连接与回调**　App 在程序启动时创建一个 MossClient，为各类事件分别绑定回调。重连时复用该对象和回调，重建 WebSocket 连接。正常设备保持打开，旧连接的会话信息只保留内存中的 `session_id`。
- **播放与打断**　MossClient 按服务端原始分块生成 AudioChunk，并维护与协议标识的对应关系。App 收到打断通知后指示 Speaker 清理对应回答的待播音频，不主动清理操作系统缓冲区。
- **工具调用**　初版工具集合为空。MossClient 根据执行模式生成注册信息，`handler` 仅供本地调用。App 按名称查找工具，调用 `tool.execute(arguments)` 执行 `sync` 或 `async_query` 工具，将结果交回 MossClient，并按服务端请求协调异步查询的修改和取消。
