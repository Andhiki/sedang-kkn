import asyncio
import math
import os
import platform
import random
import sys
from asyncio import Task
from typing import Callable

from prompt_toolkit import PromptSession
from prompt_toolkit.formatted_text import AnyFormattedText

from ui.tui import console, prompt_session


def is_windows() -> bool:
  return sys.platform.startswith("win") or platform.system().lower() == "windows"


def is_wsl() -> bool:
  if sys.platform != "linux":
    return False
  try:
    return "microsoft" in platform.release().lower() or "wsl" in platform.version().lower()
  except Exception:
    return False


def configure_console_encoding() -> None:
  """Ensure UTF-8 output and ANSI support on Windows consoles where possible."""
  for stream in (sys.stdout, sys.stderr):
    reconfigure = getattr(stream, "reconfigure", None)
    if callable(reconfigure):
      try:
        reconfigure(encoding="utf-8", errors="replace")
      except Exception:
        pass

  if is_windows():
    try:
      import ctypes

      kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
      # Enable ENABLE_VIRTUAL_TERMINAL_PROCESSING (0x0004) on stdout (-11)
      handle = kernel32.GetStdHandle(-11)
      mode = ctypes.c_uint32()
      if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
        kernel32.SetConsoleMode(handle, mode.value | 0x0004)
    except Exception:
      pass


async def async_input(prompt: str | AnyFormattedText = "", func: type | Callable = str, **kwargs):
  is_password = kwargs.pop("is_password", False)
  try:
    if is_password:
      session = PromptSession()
    elif prompt_session is not None:
      session = prompt_session
    else:
      session = PromptSession()
    result = await session.prompt_async(prompt, is_password=is_password, **kwargs)
    return func(result)
  except (KeyboardInterrupt, asyncio.CancelledError, EOFError):
    raise


async def load_background(status: str, job: Task):
  if job is None or job.done():
    return

  with console.status(status, spinner="dots", spinner_style="#89dceb"):
    await job


def generate_random_points(lat: float, long: float, radius_m: int) -> tuple[str, str]:
  earth_radius = 6378137.0  # (WGS84 spheroid)

  # Cap jitter at 10m so the generated point stays within the SIMASTER
  # checkpoint's server-side validation radius, regardless of the configured
  # `radius` (which is the spread, not the checkpoint's allowed area).
  jitter_radius = min(radius_m, 10)

  random_dist = math.sqrt(random.random()) * jitter_radius
  random_angle = 2 * math.pi * random.random()

  delta_lat_rad = (random_dist / earth_radius) * math.sin(random_angle)
  delta_long_rad = (random_dist / (earth_radius * math.cos(math.radians(lat)))) * math.cos(random_angle)

  delta_lat_deg = math.degrees(delta_lat_rad)
  delta_long_deg = math.degrees(delta_long_rad)

  new_lat = lat + delta_lat_deg
  new_long = long + delta_long_deg

  return (f"{new_lat:.6f}", f"{new_long:.6f}")


def env_bool(name: str, default: bool = False) -> bool:
  raw = os.getenv(name)
  if raw is None:
    return default
  return raw.strip().lower() in {"1", "true", "yes", "on", "y", "t"}


def env_int(name: str, default: int) -> int:
  try:
    return int(os.getenv(name, str(default)))
  except (TypeError, ValueError):
    return default


def env_float(name: str, default: float) -> float:
  try:
    return float(os.getenv(name, str(default)))
  except (TypeError, ValueError):
    return default


def get_usernames() -> list[str]:
  return [u.strip() for u in os.getenv("USERNAMES", "").split(",") if u.strip()]
