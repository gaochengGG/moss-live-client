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
    except Exception as exc:
        logger.error("运行失败，{}", exc)
        logger.bind(file_only=True).exception("运行异常")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
