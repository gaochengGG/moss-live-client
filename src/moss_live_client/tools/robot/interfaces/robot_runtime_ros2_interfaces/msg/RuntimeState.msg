# Runtime 整体状态投影（初版）
#
# 建议发布 topic：/runtime/state
# 本消息不是第二套状态机；数据应投影自 Runtime、ExecutionRegistry
# 和 AutoChargeController 等权威状态源。

# 状态生成时刻（ROS time）
builtin_interfaces/Time stamp

# 每次状态变化的唯一 ID，订阅方用于去重
string event_id

# Runtime 整体状态：idle | executing | paused | stopping | charging | fault
string runtime_state

# 当前活动：none | navigation | play_script | route | charge | system
string activity

# 关联的 Execution ID；无关联 Execution 时为空
string execution_id

# Execution 状态；无关联 Execution 时为空
# pending | running | pausing | paused | resuming | succeeded | failed | canceled
string execution_state

# Location / Script / Route 等语义目标 ID；无目标时为空
string target_id

# 稳定错误码；非失败状态为空
string code

# 人类可读的状态说明，不用于程序分支
string message

# true 表示语音服务可播报 announcement
bool should_announce

# 建议播报文本；should_announce=false 时为空
string announcement
