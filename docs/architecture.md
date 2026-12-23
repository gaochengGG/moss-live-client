# MOSS-Live 终端客户端初版架构

App 负责组装模块、协调控制流程。音视频数据和播放反馈在模块间直接传递，无需 App 逐帧转发。功能范围与异常处理规则见[初版需求](requirements.md)。

## 模块职责

虚线表示 App 对模块的调用与协调，实线表示数据传递和服务端通信。

```mermaid
flowchart TB
    App["App · 流程协调"]
    App -.-> Config["Config · 配置"]
    App -.-> Audio["Audio · 麦克风与扬声器"]
    App -.-> Client["MossClient · 协议与通信"]
    App -.-> Video["Video · 摄像头与编码器"]
    App -.-> Tools["Tools · 工具执行"]
    Tools -->|播报通知| App
    Audio -->|麦克风音频、播放反馈| Client
    Client -->|助手音频| Audio
    Video -->|编码后的视频帧| Client
    Client <-->|WebSocket| Server["MOSS 服务端"]
```

| 模块 | 职责 |
| --- | --- |
| App | 管理程序生命周期和重连，分发配置，协调设备与工具调用，通过统一日志记录问答、工具调用和用量。 |
| Config | 读取并校验配置。App 只向各模块传入其所需的配置。 |
| Audio | 麦克风采集与扬声器播放分文件。播放部分负责停止指定回答并反馈实际播放进度。 |
| Video | 摄像头采集与视频编码分文件。Video 内部衔接采集和编码，对外提供编码后的画面。 |
| MossClient | 负责单次 MOSS 连接、协议解析、媒体收发和回执。其他模块无需解析 MOSS 原始消息。 |
| Tools | 提供工具描述，执行工具并返回结果或失败原因。 |

各模块共用一个 logger，直接记录自身的运行状态和异常。`logger.py` 统一配置终端与文件输出，详见[日志约定](implementation.md#日志约定)。

## 数据传递与控制

App 直接向模块发出控制指令，并为不同事件分别设置回调。模块通过回调交付数据或通知事件，无需知道接收方是谁。

### 播放与打断

MossClient 维护音频片段与回答的对应关系。扬声器直接向 MossClient 反馈实际播放进度，App 只在需要打断时发出停止指令。

```mermaid
sequenceDiagram
    participant S as MOSS 服务端
    participant M as MossClient
    participant A as App
    participant P as 扬声器
    S->>M: 音频片段及关联信息
    M->>P: 音频片段及标识
    alt 片段完整播完
        P-->>M: 片段已播完
        M->>S: 片段播放回执
    else 片段播放中被打断
        S->>M: 停止指定回答
        M-->>A: 通知打断
        A->>P: 停止对应回答
        P-->>M: 已停止，反馈当前片段已播时长
        M->>S: 停止播放回执
    end
```

收到服务端的音频发送结束通知，且整条回答实际播完后，MossClient 再发送整条回答的播放完成回执。

### 待机与工具调用

- **待机与唤醒**　MossClient 通知 App，App 控制视频上传的暂停与恢复。麦克风持续采集并上传音频。
- **工具调用**　MossClient 通知 App，App 调用 Tools，再将结果交给 MossClient 回传。工具注册时声明 `sync` 或 `async_query`，两者共用执行流程。App 按服务端请求协调异步查询的修改和取消。
- **工具通知**　App 启动时绑定 `tools.on_notify`，退出时解除绑定。工具调用 `notify(text)` 后，App 将文本交给事件循环中的 MossClient 请求播报。

## 并发与生命周期

App 主流程和网络通信采用 `asyncio`。阻塞式设备操作按需使用独立线程。工具执行与网络收发、音视频处理相互独立。

| 阶段 | 职责与行为 |
| --- | --- |
| 启动 | App 加载配置，初始化工具和设备。工具列表可为空。麦克风和扬声器就绪后再连接 MOSS。 |
| 建立连接 | MossClient 与服务端协商媒体参数。启用视频时，Video 按协商结果配置编码器。 |
| 断线重连 | App 保持正常设备打开，停止旧连接的媒体传输和播放，尝试取消未完成的工具调用，丢弃旧连接的工具结果。会话信息仅保留内存中的 `session_id`，优先恢复原会话，无法恢复时再新建。 |
| 退出 | App 结束通话并释放设备。 |
