import asyncio

from .app import App
from .config import load_config
from .logger import configure_logging, logger


def main():
    try:
        config = load_config()
    except ValueError as exc:
        configure_logging()
        logger.error("配置错误，{}", exc)
        return 1
    configure_logging(config.moss.api_key)
    try:
        asyncio.run(App(config).run())
    except KeyboardInterrupt:
        logger.info("通话已结束")
    except Exception as exc:  # noqa: BLE001 - 入口统一记录异常并返回非零退出码
        logger.error("运行失败，{}", exc)
        logger.exception("运行异常", file_only=True)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
