import sys
import traceback

from loguru import logger


def configure_logging(api_key: str = ""):
    def redact(record):
        # 异常文本也可能包含密钥，先合并堆栈再统一脱敏。
        if record["exception"]:
            record["message"] += "\n" + "".join(traceback.format_exception(*record["exception"]))
            record["exception"] = None
        if api_key:
            record["message"] = record["message"].replace(api_key, "[已隐藏]")

    def terminal_format(record):
        role = record["extra"].get("role")
        label = {"用户": "<cyan>用户</cyan>", "助手": "<green>助手</green>"}.get(
            role, "<level>{level}</level>"
        )
        return "<dim>{time:HH:mm:ss}</dim> " + label + " {message}\n"

    def file_format(record):
        role = record["extra"].get("role")
        prefix = "{extra[role]} " if role else ""
        return "{time:YYYY-MM-DD HH:mm:ss.SSS} {level} {file}:{line} " + prefix + "{message}\n"

    logger.remove()
    logger.configure(patcher=redact)
    logger.add(
        sys.stderr,
        format=terminal_format,
        diagnose=False,
        filter=lambda r: not r["extra"].get("file_only"),
    )
    logger.add(
        "logs/{time:YYYY-MM-DD}.log",
        format=file_format,
        rotation="00:00",
        retention="7 days",
        enqueue=True,
        diagnose=False,
    )
