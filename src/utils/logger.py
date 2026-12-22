import logging
import os
from logging.handlers import RotatingFileHandler
from pathlib import Path

from rich.logging import RichHandler

_configured = False


def get_log_dir() -> Path:
  return Path(os.getenv("LOG_DIR", "logs"))


def setup_logging(level: str | None = None, headless: bool = False) -> logging.Logger:
  global _configured
  logger = logging.getLogger("kkn")

  log_level = (level or os.getenv("LOG_LEVEL", "INFO")).upper()
  if _configured:
    if level:
      logger.setLevel(log_level)
    return logger

  logger.setLevel(log_level)
  logger.propagate = False

  if not headless:
    console_handler = RichHandler(show_time=True, show_level=True, show_path=False, markup=True, rich_tracebacks=True)
    console_handler.setLevel(log_level)
    console_handler.setFormatter(logging.Formatter("%(message)s"))
    logger.addHandler(console_handler)

  log_dir = get_log_dir()
  log_file = log_dir / "kkn.log"
  try:
    max_bytes = int(os.getenv("LOG_MAX_BYTES", str(1024 * 1024)))
  except ValueError:
    max_bytes = 1024 * 1024
  try:
    backup_count = int(os.getenv("LOG_BACKUP_COUNT", "7"))
  except ValueError:
    backup_count = 7

  try:
    log_dir.mkdir(parents=True, exist_ok=True)
    file_handler = RotatingFileHandler(log_file, maxBytes=max_bytes, backupCount=backup_count, encoding="utf-8")
    file_handler.setLevel(log_level)
    file_handler.setFormatter(
      logging.Formatter("%(asctime)s %(levelname)-8s %(name)s: %(message)s", datefmt="%Y-%m-%d %H:%M:%S")
    )
    logger.addHandler(file_handler)
  except OSError:
    pass

  _configured = True
  return logger


def get_logger(name: str | None = None) -> logging.Logger:
  if not _configured:
    setup_logging()
  return logging.getLogger("kkn" if name is None else f"kkn.{name}")
