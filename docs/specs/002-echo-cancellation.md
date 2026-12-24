# 002 软件回声消除

助手外放时，客户端持续采集麦克风音频。WebRTC AEC3 根据系统播放的声音抑制回声，保留用户的插话，让用户能在助手说话时打断它。

## 配置

在 `config.local.json` 的 `audio` 下增加可选的 `aec`。省略或关闭时沿用原有链路，无需加载动态库或启动参考音频采集。

```json
{
  "audio": {
    "microphone": null,
    "speaker": null,
    "aec": {
      "enabled": false,
      "monitor": null,
      "delay_ms": 100
    }
  }
}
```

- `microphone` 和 `speaker` 沿用原有设备选择。设为 `null` 时使用默认设备。
- `monitor` 为 `null` 时监听系统默认输出，也可填写具体的监视源名称。**实际播放必须经过所监听的输出设备**。指定其他扬声器时需自行匹配，客户端不自动关联。
- `delay_ms` 是传给 WebRTC 的延迟估计值，不增加发送等待时间。默认值沿用 `py-xiaozhi` 在 20 ms 帧长下的计算结果（40 + 3 × 20），实际效果需在目标设备上验证。

## 音频链路

App 在初始化时选择麦克风回调。关闭时直接调用 `MossClient.send_audio`，开启时经过 AEC，每个麦克风音频块只上传一次。

```mermaid
flowchart LR
    Mic[Microphone] -->|关闭时直接上传| Client[MossClient]
    Mic -->|开启时送入| AEC
    Monitor[PulseMonitor] -->|播放参考| AEC
    AEC -->|处理后的麦克风音频| Client
    Client --> Speaker --> Output[系统音频输出]
    Output -.-> Monitor
```

- `audio/aec/pulse_monitor.py` 通过 `parec` 异步读取 PulseAudio 或 PipeWire 的 PulseAudio 兼容服务提供的参考音频。参考音频只供 AEC 使用。
- `audio/aec/aec.py` 管理 PulseMonitor 和 WebRTC 引擎。两路输入均为 16 kHz 单声道 PCM16，每 20 ms 一块。引擎按 10 ms 处理，麦克风音频合并回 20 ms 上传。扬声器仍以 48 kHz 播放。
- `audio/aec/webrtc_apm/` 复用 `py-xiaozhi` 的 ctypes 封装和 Linux x64、ARM64 动态库。保留 AEC 内部默认滤波，不额外开启降噪或自动增益。

采集参考音频和调用引擎共用现有 asyncio 事件循环。App 只负责配置回调及启停 AEC，Microphone、Speaker 和 MossClient 保持不变。

## 生命周期与异常

AEC 随音频设备启动和重建。打断、语音待机和网络重连不重建 AEC。关闭时先停止 Monitor，再释放引擎。

| 场景 | 处理 |
| --- | --- |
| 引擎或 Monitor 初始化失败、参考采集中断 | 记录警告，继续上传原始麦克风音频。 |
| 单次音频处理失败 | 当前块原样上传。连续失败 5 次后停用 AEC 并记录错误。 |
| AEC 已停用 | 不单独重试，等下次音频设备初始化时再启动。 |

旁路期间，外放的助手语音可能再次被识别，甚至误触发工具调用。

## 验收

- [ ] 旧配置和关闭 AEC 的配置都能直接通话。开启后验证默认和指定 Monitor，确认参考音频不上传、麦克风音频不重复发送。
- [ ] 模拟启动失败、参考中断和连续处理失败，验证旁路。网络重连不重复创建资源，音频设备重开时可重新启用，退出后无残留 `parec` 进程。
- [ ] 在目标设备上对比开关前后的外放回声，验证同时说话时仍能插话打断，测量处理耗时并检查音频连续性。
