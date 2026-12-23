"""动作清单是工具说明、参数枚举和搭配校验的共同来源。修改后重启客户端。"""

SUBMIT = "submit_robot_command"
CONTROL = "control_robot_command"

COMMANDS = {
    "navigate_to_location": {
        "description": "机器人移动到指定地点。",
        "targets": {
            "nurse_station": "护士站。示例：“去护士站”。",
        },
    },
    "play_script": {
        "description": "播放指定的讲解剧本。",
        "targets": {
            "script_001": "剧本 001。示例：“播放剧本001”。",
            "script_002": "剧本 002。示例：“播放剧本002”。",
            "script_003": "剧本 003。示例：“播放剧本003”。",
        },
    },
    "start_route": {
        "description": "执行预设路线任务。",
        "targets": {
            "route_001": "路线 001。示例：“执行路线001”。",
            "route_002": "路线 002。示例：“执行路线002”。",
            "route_003": "路线 003。示例：“执行路线003”。",
        },
    },
}


CONTROLS = {
    "pause_execution": "暂停",
    "resume_execution": "继续",
    "stop": "停止",
}


def validate_command(intent: str, target_id: str):
    if intent not in COMMANDS or target_id not in COMMANDS[intent]["targets"]:
        raise ValueError("机器人动作或目标不匹配")


def validate_control(intent: str):
    if intent not in CONTROLS:
        raise ValueError("不支持的机器人控制动作")


def submit_description() -> str:
    lines = [
        "根据用户要求，控制机器人导航、播放讲解或执行路线。",
        "受理成功只表示请求已提交，不能据此宣称任务已完成。",
        "允许的参数搭配：",
    ]
    for intent, command in COMMANDS.items():
        lines.append(f"intent = {intent}：{command['description']} target_id 可选：")
        for target_id, description in command["targets"].items():
            lines.append(f'- "{target_id}"：{description}')
    lines.append("只能使用上述搭配，不得自行生成 ID。动作或目标不明确时先追问，不调用工具。")
    return "\n".join(lines)


def submit_parameters() -> dict:
    return {
        "type": "object",
        "properties": {
            "intent": {
                "type": "string",
                "description": "要执行的动作，结合工具说明选择。",
                "enum": list(COMMANDS),
            },
            "target_id": {
                "type": "string",
                "description": "所选动作对应的目标 ID，必须使用工具说明中的合法搭配。",
                "enum": list(
                    dict.fromkeys(
                        target_id
                        for command in COMMANDS.values()
                        for target_id in command["targets"]
                    )
                ),
            },
        },
        "required": ["intent", "target_id"],
        "additionalProperties": False,
    }


def control_description() -> str:
    actions = "、".join(f"{name}（{intent}）" for intent, name in CONTROLS.items())
    return (
        f"控制本客户端启动的当前机器人任务，支持{actions}。"
        "动作不明确时先追问，无需提供 ID。受理成功不代表执行完成。"
    )


def control_parameters() -> dict:
    return {
        "type": "object",
        "properties": {"intent": {"type": "string", "enum": list(CONTROLS)}},
        "required": ["intent"],
        "additionalProperties": False,
    }
