"""Журнал radar.* без изменения корневого логгера приложения."""
import logging
import re
from contextlib import contextmanager
from logging.handlers import RotatingFileHandler
from time import perf_counter

from radar.core.config import Settings


class SafeFormatter(logging.Formatter):
    def __init__(self, settings: Settings):
        super().__init__("%(asctime)s %(levelname)s %(name)s %(message)s")
        self.secrets = (settings.credentials, settings.database_url.get_secret_value())

    def format(self, record):
        text = super().format(record)
        for secret in self.secrets:
            if secret:
                text = text.replace(secret, "***")
        text = re.sub(r"(?i)(://)[^/\s@]+@", r"\1***@", text)
        text = re.sub(r"(?i)\b(bearer|basic)\s+\S+", r"\1 ***", text)
        text = re.sub(r"(?i)\b(token|password|gigachat_credentials|api_key)\s*[:=]\s*\S+", r"\1=***", text)
        return text.replace("\r", " ").replace("\n", " ")


def configure_logging(settings: Settings):
    logger = logging.getLogger("radar")
    logger.setLevel(settings.log_level)
    logger.propagate = False
    for handler in list(logger.handlers):
        if isinstance(handler.formatter, SafeFormatter):
            logger.removeHandler(handler)
            handler.close()
    handlers = [logging.StreamHandler()]
    if settings.radar_log_file:
        path = settings.radar_data_dir / "logs" / "radar.log"
        path.parent.mkdir(parents=True, exist_ok=True)
        handlers.append(RotatingFileHandler(path, maxBytes=2_000_000, backupCount=3, encoding="utf-8"))
    for handler in handlers:
        handler.setFormatter(SafeFormatter(settings))
        logger.addHandler(handler)


@contextmanager
def operation(name: str, publication_id: str = "-"):
    logger = logging.getLogger("radar." + name)
    start = perf_counter()
    logger.info("start publication_id=%s", publication_id)
    try:
        yield logger
    except Exception as exc:
        logger.error("error=%s publication_id=%s elapsed_ms=%.0f",
                     type(exc).__name__, publication_id, (perf_counter() - start) * 1000)
        raise
    else:
        logger.info("end publication_id=%s elapsed_ms=%.0f", publication_id, (perf_counter() - start) * 1000)
