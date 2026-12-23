# 001 机器人语音控制

用户可以通过语音启动导航、播放剧本、执行路线，并对本客户端启动的任务发出暂停、继续或停止请求。机器人受理任务后，用户可以继续正常对话。任务结束时，客户端按机器人服务端的要求播报结果。

## 启用方式

在 `config.json` 中提供示例，运行时读取 `config.local.json` 的顶层配置。

```json
{
  "robot": {
    "enabled": false
  }
}
```

省略 `robot.enabled` 时默认关闭。关闭时不导入 ROS2，不注册机器人工具，原有客户端可独立运行。启用时需要本机 ROS2 环境及已编译、已加载的 `robot_runtime_ros2_interfaces` 接口包。

客户端与 ROS2 使用匹配的 Python 解释器。当前开发环境为 Ubuntu 22.04、Humble 和 Python 3.10，升级目标为 Ubuntu 24.04、Jazzy 和 Python 3.12。

## 工具与参数

两个工具均使用 `sync`，只等待 ROS2 服务返回受理结果。**受理成功仅表示请求已提交，助手不能据此宣称任务已完成。**

| 工具 | 必填参数 | 用途 |
| --- | --- | --- |
| `submit_robot_command` | `intent`、`target_id` | 启动任务 |
| `control_robot_command` | `intent` | 控制本客户端启动的当前任务 |

| 启动动作 `intent` | 允许的 `target_id` 值 |
| --- | --- |
| 导航 `navigate_to_location` | `nurse_station` |
| 播放剧本 `play_script` | `script_001`、`script_002`、`script_003` |
| 执行路线 `start_route` | `route_001`、`route_002`、`route_003` |

控制动作仅包括暂停 `pause_execution`、继续 `resume_execution` 和停止 `stop`。模型无需提供执行 ID。

沿用 `xiao-server` 提交 `69a927b9b5a04` 的 `core/robot_runtime/commands.py` 写法，在本地静态维护动作清单。工具描述、参数枚举和本地搭配校验共用这份清单。修改后重启生效。

- 工具描述要求模型在动作或目标不明确时先追问，禁止自行生成 ID。沿用现有工具注册机制，无需向全局提示词重复写入工具描述。
- 本地拒绝非法动作和错误搭配。例如 `play_script` 不能搭配 `nurse_station`。

## 提交、控制与播报

```mermaid
sequenceDiagram
    participant M as MOSS-Live
    participant A as 客户端（MossClient 与 App）
    participant R as Robot
    participant S as 机器人服务端
    M->>A: 调用 submit_robot_command
    A->>R: 执行工具
    R->>S: /runtime/submit_command
    S-->>R: 受理结果及 execution_id
    R-->>A: accepted、code、message
    A-->>M: 回传工具结果，发起续答
    Note over M,S: 任务执行期间可继续对话或调用控制工具
    S-->>R: /runtime/state 发布当前任务终态
    opt should_announce 为 true
        R-->>A: notify(announcement)
        A->>M: response.create 请求原文播报
    end
```

### 服务请求

两个工具共用 `/runtime/submit_command` 服务。下表中的字段属于 ROS2 请求。

| 请求 | `command_id` | `intent` | `target_id` |
| --- | --- | --- | --- |
| 启动 | 客户端生成的命令 ID | 启动动作 | 清单中的目标 ID |
| 控制 | 空字符串 | 控制动作 | 当前任务的 `execution_id` |

- 机器人服务端同一时间只允许一个任务执行，由它决定是否受理新请求。客户端不维护忙碌、运行、暂停等状态，也不因已有任务而拦截新的启动请求。
- 启动请求获受理后，Robot 保存响应中的 `execution_id`。启动被拒绝时保留原 ID。控制响应不覆盖当前 ID。
- 没有当前 ID 时，控制工具直接返回“当前没有正在执行的任务”，不发送 ROS2 请求。
- 收到服务响应后，只将 `accepted`、`code`、`message` 三个字段原样返回给 MOSS-Live。执行 ID 仅在 Robot 内部使用。

**已知接口差异**　按约定沿用 `xiao-server` 的控制请求格式，`stop` 也携带当前执行 ID。当前 `robotbase` 要求 `stop` 的 `target_id` 为空，会拒绝该请求。客户端原样返回拒绝结果，不改发全局停止命令。

### 状态通知

Robot 订阅 `/runtime/state`，仅处理与本地当前执行 ID 匹配的任务。忽略空 ID 和其他任务的消息。

- 收到 `succeeded`、`failed` 或 `canceled` 时清空当前 ID，即使无需播报也要清空。后续心跳不会重复播报。
- 终态消息中 `should_announce` 为真时，调用现有的 `notify(announcement)` 原文播报，不翻译、不映射、不打断当前回答。无需保留原工具的 `call_id`。

## 模块与生命周期

在 [tools/](../../src/moss_live_client/tools/) 下新增 `robot/`，沿用现有 `Tool`、`TOOLS`、`Tool.execute()` 和 `notify()`。

| 文件 | 职责 |
| --- | --- |
| `core.py` | 根据开关在 `init_tools()`、`close_tools()` 中调用机器人模块的初始化与释放入口。 |
| `robot/__init__.py` | 创建并持有一个 Robot 实例，将两个工具的 handler 分别绑定到该实例的 `submit_command` 和 `control_command`，注册工具，退出时释放资源。 |
| `robot/commands.py` | 维护动作清单、工具描述、参数定义和校验规则。 |
| `robot/robot.py` | 管理 ROS2 资源、提交与控制请求、当前执行 ID 及状态回调。 |
| `robot/interfaces/robot_runtime_ros2_interfaces/` | 复用上述提交的最小接口包，含 `srv/SubmitCommand.srv`、`msg/RuntimeState.msg`、`CMakeLists.txt` 和 `package.xml`。用 colcon 独立编译，不提交生成物。 |

启用后在 App 启动时初始化一次。Robot 在客户端进程内创建一个 ROS2 节点、一个服务客户端和一个状态订阅，用独立线程运行 `SingleThreadedExecutor`。退出时停止执行器、等待线程结束、释放节点和 ROS2 上下文。

| 场景 | 行为 |
| --- | --- |
| 缺少本地 ROS2 环境、接口包或节点初始化失败 | 提示错误并退出。 |
| 机器人服务端未启动 | 语音客户端正常启动。调用时检查服务是否就绪，不可用立即返回失败。 |
| 服务受理响应超时 | 最多等待 10 秒，超时返回工具调用失败，保持通话，不自动重试。 |
| MOSS-Live 断线重连 | 沿用客户端现有逻辑，不重新初始化 Robot，不做任务恢复或通知补发。 |

## 验收

- [ ] 关闭机器人功能时，无 ROS2 环境也能正常对话。启用后两个工具共用一个 Robot 实例，重连不重复注册或创建线程。
- [ ] 说“执行路线 001”，受理后立即得到回复。路线尚未结束时可以继续问答，暂停和继续请求携带该次执行 ID。
- [ ] 新任务被拒绝后仍能控制原任务。无当前任务时不发送控制请求，参数搭配错误时不发送启动请求。`stop` 被拒绝时如实返回。
- [ ] 匹配任务的终态按播报标志处理，播报内容与 `announcement` 一致。其他任务、重复心跳均不触发播报。终态后不能继续控制已结束的任务。
- [ ] 服务不可用或响应超时时通话保持正常。退出后 ROS2 线程和资源均已释放。
