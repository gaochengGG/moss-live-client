# 初版实现参考

实现范围以[需求](requirements.md)、[架构](architecture.md)和[类设计](class-design.md)为准，技术选型与编码顺序见[开发计划](implementation.md)。下表仅供借鉴，协议细节以 [MOSS-Live API 文档](https://platform.moss.cn/docs/reference/moss-live/)为准。涉及新增行为、接口、约束或故障策略时，先讨论并确认。

| 实现位置 | 参考源码 | 借鉴范围 |
| --- | --- | --- |
| MossClient · 建连 | [moss-phone](https://github.com/DaBinBinah/moss-phone/blob/ad9cf7e12a461edfe6352fece8b088c49a666995/src/lib/session-setup.mjs#L35-L74) | 按顺序发送会话配置并检查回执。配置错误仍按需求提示并退出。 |
| MossClient · 下行音频 | [OpenHer](https://github.com/gnipbao/OpenHer/blob/38a18a14d3b14278396053c9628c5f0522b69b93/apps/gateway/src/mossClient.ts#L601-L617) | 将音频关联信息与紧随的 PCM 配对，组成 AudioChunk 直接交给 Speaker。 |
| Speaker · 连续播放 | [gsyzycww](https://github.com/gsyzycww/moss-live/blob/0511ac3df9571c6cd0795f3e009e51259f57311c/app/static/js/player.js#L61-L118) | 保留原始分块，按顺序播放。只借鉴排队逻辑，浏览器缓冲参数不作为本地设备默认值。 |
| Speaker · 打断 | [WhiteCells](https://github.com/WhiteCells/moss-live/blob/5ccbe46884fbfb62185eac6e4dc9f2305cba6baa/frontend/src/audio/audio.ts#L97-L146) | 按回答标识清理待播音频，反馈当前未完成片段的已播时长。协议回执由 MossClient 发送。 |
| Video、VideoEncoder · 视频帧 | [OpenHer 采集](https://github.com/gnipbao/OpenHer/blob/38a18a14d3b14278396053c9628c5f0522b69b93/apps/web/src/video/videoCapture.ts#L269-L282)与[编码输出](https://github.com/gnipbao/OpenHer/blob/38a18a14d3b14278396053c9628c5f0522b69b93/apps/web/src/video/videoCapture.ts#L119-L148) | 关联画面采集时的音频采样计数、编码结果和关键帧标记。由 MossClient 封装发送。 |
| MossClient、App · 终端问答 | [WhiteCells](https://github.com/WhiteCells/moss-live/blob/5ccbe46884fbfb62185eac6e4dc9f2305cba6baa/frontend/src/lib/transcript.ts#L47-L96) | 将文字修订关联到原发言，打断时采用服务端返回的已听文字。终端只展示最终文字。 |
| MossClient · 工具调用 | [advisor-voice](https://github.com/a498890385-lab/advisor-voice/blob/7c77799b406ae43f535d5861087c080ea2655147/app/web/js/public-session.js#L48-L84)、[moss-live-web](https://github.com/oadank/moss-live-web/blob/9d60f64c26aa48ebdb1effb4555864a3a06e35fc/server.mjs#L1017-L1023) | 同一调用可能出现在两个事件中，按 `call_id` 只通知 App 执行一次。结果写入确认后再请求续答。初版工具集合保持为空。 |
