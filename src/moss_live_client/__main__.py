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
    logger.info("配置已加载")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
