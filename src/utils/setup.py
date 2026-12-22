import importlib
import json
import os
import platform
import sys
from pathlib import Path

from dotenv import load_dotenv
from rich import box
from rich.panel import Panel
from rich.prompt import Confirm, Prompt
from rich.table import Table

from ui.tui import console, print_log
from utils.common import is_windows, is_wsl
from utils.credentials import get_credentials_file, load_credentials
from utils.locations import load_location_config


def _check_import(module_name: str) -> tuple[bool, str]:
  try:
    importlib.import_module(module_name)
    return True, "ok"
  except (ImportError, OSError) as e:
    return False, str(e)


def _format_env_state(name: str, secret: bool = False) -> str:
  val = os.getenv(name, "").strip()
  if not val:
    return "[yellow]not set[/]"
  if secret:
    return "[green]set[/]"
  return f"[green]{val}[/]"


def run_doctor() -> int:
  """Check environment, dependencies, and config files without exposing secrets."""
  env_path = Path(".env")
  loc_path = Path(os.getenv("LOCATIONS_FILE", "locations.yaml"))
  creds_path = get_credentials_file()

  os_label = f"{platform.system()} {platform.release()}"
  if is_wsl():
    os_label += " (WSL)"

  console.print(
    Panel(
      f"[bold]OS:[/] {os_label}\n"
      f"[bold]Python:[/] {sys.version.split()[0]} ({sys.executable})\n"
      f"[bold]Working Dir:[/] {Path.cwd()}",
      title="[bold #89dceb]Environment[/]",
      expand=False,
    )
  )

  if is_wsl() and str(Path.cwd()).startswith("/mnt/"):
    print_log(
      "You are running inside `/mnt/...` on WSL. Cloning into your Linux home (`~/`) is much faster for Python/venv.",
      "WARN",
    )

  # Dependency checks
  dep_table = Table(box=box.ROUNDED, title="Dependencies")
  dep_table.add_column("Component")
  dep_table.add_column("Status")
  dep_table.add_column("Notes")

  core_deps = [
    ("httpx", "HTTP client"),
    ("requests", "OAuth HTTP client"),
    ("rich", "Terminal UI"),
    ("prompt_toolkit", "Interactive prompts"),
    ("selectolax", "HTML parser"),
    ("yaml", "locations.yaml parser"),
    ("dotenv", ".env loader"),
    ("cachelib", "Session cache"),
    ("tap", "CLI parser"),
    ("ics", "Calendar export"),
  ]
  core_ok = True
  missing_core: list[str] = []
  for mod, _desc in core_deps:
    ok, _err = _check_import(mod)
    if not ok:
      core_ok = False
      missing_core.append(mod)

  dep_table.add_row(
    "Core packages",
    "[green]✓ OK[/]" if core_ok else "[red]✗ Missing[/]",
    "All installed" if core_ok else f"Missing: {', '.join(missing_core)}",
  )

  ocr_ok, ocr_err = _check_import("ddddocr")
  dep_table.add_row(
    "Captcha OCR (ddddocr)",
    "[green]✓ OK[/]" if ocr_ok else "[yellow]– Unavailable[/]",
    "Ready for SSO captcha fallback" if ocr_ok else ocr_err,
  )

  pdf_ok, pdf_err = _check_import("weasyprint")
  pdf_note = "PDF reports enabled"
  if not pdf_ok:
    pdf_note = (
      "HTML & ICS still work. For PDF on Windows/WSL install GTK/Pango or see README."
      if is_windows() or is_wsl()
      else f"Unavailable ({pdf_err})"
    )
  dep_table.add_row(
    "PDF Export (weasyprint)",
    "[green]✓ OK[/]" if pdf_ok else "[yellow]– Optional/Missing[/]",
    pdf_note,
  )

  console.print(dep_table)

  # Config files & env vars
  cfg_table = Table(box=box.ROUNDED, title="Configuration")
  cfg_table.add_column("Item")
  cfg_table.add_column("Status")

  cfg_table.add_row(".env file", "[green]found[/]" if env_path.exists() else "[yellow]missing (run --setup)[/]")
  cfg_table.add_row("SIMASTER_USERNAME", _format_env_state("SIMASTER_USERNAME"))
  cfg_table.add_row("SIMASTER_PASSWORD", _format_env_state("SIMASTER_PASSWORD", secret=True))
  cfg_table.add_row("SIMASTER_CLIENT_ID", _format_env_state("SIMASTER_CLIENT_ID", secret=True))
  cfg_table.add_row("SIMASTER_CLIENT_SECRET", _format_env_state("SIMASTER_CLIENT_SECRET", secret=True))

  locations, user_locations, default_loc = load_location_config()
  if locations:
    cfg_table.add_row(
      "Locations config",
      f"[green]{len(locations)} site(s), {len(user_locations)} user(s), default={default_loc or 'none'}[/]",
    )
  else:
    lat = os.getenv("KKN_LOCATION_LATITUDE", "").strip()
    lon = os.getenv("KKN_LOCATION_LONGITUDE", "").strip()
    qr = os.getenv("QR_CODE_VALUE", "").strip()
    if lat and lon and qr:
      cfg_table.add_row("Single-location (.env)", f"[green]QR={qr}, ({lat}, {lon})[/]")
    else:
      cfg_table.add_row(
        "Location config",
        f"[yellow]not configured[/] (no {loc_path.name} and QR_CODE_VALUE/KKN_LOCATION_* unset)",
      )

  creds = load_credentials() if (os.getenv("SIMASTER_CREDENTIALS") or creds_path.exists()) else {}
  if creds:
    non_empty = sum(1 for v in creds.values() if v)
    cfg_table.add_row("Group credentials", f"[green]{non_empty}/{len(creds)} user(s) with password[/]")
  else:
    cfg_table.add_row("Group credentials", "[dim]not configured (optional — only for group reports / proker presensi)[/]")

  ai_provider = os.getenv("AI_PROVIDER", "gemini").strip().lower()
  if ai_provider in ("", "none", "off", "disabled", "false"):
    cfg_table.add_row("AI provider", "[dim]disabled[/]")
  elif ai_provider == "ollama":
    ai_ok = bool(os.getenv("OLLAMA_BASE_URL"))
    cfg_table.add_row("AI (ollama)", "[green]configured[/]" if ai_ok else "[dim]OLLAMA_BASE_URL not set[/]")
  elif ai_provider in ("openai", "openai_compatible", "openai-compatible", "openrouter", "groq", "deepseek", "lmstudio", "custom"):
    ai_ok = bool(os.getenv("OPENAI_API_KEY") or os.getenv("OPENAI_BASE_URL"))
    cfg_table.add_row(f"AI ({ai_provider})", "[green]configured[/]" if ai_ok else "[dim]OPENAI_API_KEY / OPENAI_BASE_URL not set[/]")
  else:
    ai_ok = bool(os.getenv("GEMINI_API_KEY"))
    cfg_table.add_row("AI (gemini)", "[green]configured[/]" if ai_ok else "[dim]GEMINI_API_KEY not set[/]")

  drive_ok = bool(os.getenv("GDRIVE_FOLDER_ID") and os.getenv("GDRIVE_SERVICE_ACCOUNT_JSON"))
  cfg_table.add_row("Google Drive upload", "[green]configured[/]" if drive_ok else "[dim]not configured (optional)[/]")

  console.print(cfg_table)

  has_auth = bool(os.getenv("SIMASTER_USERNAME") and os.getenv("SIMASTER_PASSWORD"))
  has_oauth = bool(os.getenv("SIMASTER_CLIENT_ID") and os.getenv("SIMASTER_CLIENT_SECRET"))
  has_loc = bool(locations) or bool(
    os.getenv("QR_CODE_VALUE") and os.getenv("KKN_LOCATION_LATITUDE") and os.getenv("KKN_LOCATION_LONGITUDE")
  )

  if not core_ok:
    print_log("Core Python dependencies are missing. Run `uv sync` or `pip install -r requirements.txt`.", "ERROR")
    return 1

  if has_auth and has_oauth and has_loc:
    print_log("Ready for all modes (TUI, daily check-in, reports).", "SUCCESS")
  elif has_auth:
    print_log("Ready for interactive TUI logbook mode. Add OAuth + location config if you want daily check-in (-s).", "WARN")
  else:
    print_log("Not configured yet. Run `python src/main.py --setup` to create `.env`.", "WARN")
  return 0


def _write_env_file(values: dict[str, str], path: Path = Path(".env")) -> None:
  lines = [
    "# Generated by `kkn --setup`",
    "",
    "# === Required: SIMASTER SSO credentials ===",
    f"SIMASTER_USERNAME={values.get('SIMASTER_USERNAME', '')}",
    f"SIMASTER_PASSWORD={values.get('SIMASTER_PASSWORD', '')}",
    "",
    "# === Daily Check-in (VNEXT OAuth + Location) ===",
    f"SIMASTER_CLIENT_ID={values.get('SIMASTER_CLIENT_ID', '')}",
    f"SIMASTER_CLIENT_SECRET={values.get('SIMASTER_CLIENT_SECRET', '')}",
    f"SIMASTER_REDIRECT_URI={values.get('SIMASTER_REDIRECT_URI', 'id.ac.ugm.student.vnext.simaster://oauth2')}",
    "",
    f"QR_CODE_VALUE={values.get('QR_CODE_VALUE', '')}",
    f"KKN_LOCATION_LATITUDE={values.get('KKN_LOCATION_LATITUDE', '')}",
    f"KKN_LOCATION_LONGITUDE={values.get('KKN_LOCATION_LONGITUDE', '')}",
    f"KKN_LOCATION_RADIUS_METERS={values.get('KKN_LOCATION_RADIUS_METERS', '50')}",
    f"USERNAMES={values.get('USERNAMES', '')}",
    "",
    "# === Optional: AI drafting & narrative ===",
    f"AI_PROVIDER={values.get('AI_PROVIDER', 'gemini')}",
    f"GEMINI_API_KEY={values.get('GEMINI_API_KEY', '')}",
    f"GEMINI_MODEL={values.get('GEMINI_MODEL', 'gemini-3-flash-preview')}",
    f"OPENAI_BASE_URL={values.get('OPENAI_BASE_URL', 'https://api.openai.com/v1')}",
    f"OPENAI_API_KEY={values.get('OPENAI_API_KEY', '')}",
    f"OPENAI_MODEL={values.get('OPENAI_MODEL', 'gpt-4o-mini')}",
    f"OLLAMA_BASE_URL={values.get('OLLAMA_BASE_URL', 'https://ollama.com')}",
    f"OLLAMA_API_KEY={values.get('OLLAMA_API_KEY', '')}",
    f"OLLAMA_MODEL={values.get('OLLAMA_MODEL', 'qwen3.5:397b')}",
    "",
    "# === Optional: Headless & runtime behavior ===",
    "PRESENSI_FILTER_MODE=time_aware",
    "IDEMPOTENT=true",
    "THROTTLE=false",
    "SHUFFLE=true",
    "MAX_RETRIES=3",
    "RETRY_BACKOFF=2.0",
    "LOG_DIR=logs",
    "LOG_LEVEL=INFO",
    "CACHE_DIR=.cache",
    "REPORT_DIR=reports",
    "",
  ]
  path.write_text("\n".join(lines), encoding="utf-8")
  if not is_windows():
    try:
      os.chmod(path, 0o600)
    except OSError:
      pass


def run_setup_wizard() -> int:
  """Interactive setup wizard to create `.env` and optionally `locations.yaml` / `credentials.json`."""
  console.print(
    Panel(
      "This wizard helps you create `.env` (and optionally `locations.yaml` / `credentials.json`).\n"
      "These files stay local and are ignored by git — never commit real passwords.",
      title="[bold #89dceb]KKN Automation Setup[/]",
      expand=False,
    )
  )

  env_path = Path(".env")
  if env_path.exists():
    if not Confirm.ask("`.env` already exists. Overwrite it with new values?", default=False):
      console.print("[yellow]Setup cancelled — existing `.env` kept.[/]")
      return 0

  values: dict[str, str] = {}
  values["SIMASTER_USERNAME"] = Prompt.ask("SIMASTER username (e.g. john.doe)").strip()
  values["SIMASTER_PASSWORD"] = Prompt.ask("SIMASTER password", password=True)

  mode = Prompt.ask(
    "What do you want to set up?",
    choices=["tui", "single", "multi"],
    default="single",
  )

  if mode in ("single", "multi"):
    console.print(
      "\n[dim]Daily check-in uses SIMASTER VNEXT mobile OAuth credentials.\n"
      "Ask the repo owner/maintainer (or a teammate who already set it up) for these,\n"
      "or leave blank for now and fill them into `.env` later.[/]"
    )
    values["SIMASTER_CLIENT_ID"] = Prompt.ask("SIMASTER_CLIENT_ID", default="").strip()
    values["SIMASTER_CLIENT_SECRET"] = Prompt.ask("SIMASTER_CLIENT_SECRET", password=True, default="")
    values["SIMASTER_REDIRECT_URI"] = Prompt.ask(
      "SIMASTER_REDIRECT_URI", default="id.ac.ugm.student.vnext.simaster://oauth2"
    ).strip()

  if mode == "single":
    values["QR_CODE_VALUE"] = Prompt.ask("Checkpoint QR_CODE_VALUE (numeric)", default="").strip()
    values["KKN_LOCATION_LATITUDE"] = Prompt.ask("KKN site latitude (e.g. -7.9547)", default="").strip()
    values["KKN_LOCATION_LONGITUDE"] = Prompt.ask("KKN site longitude (e.g. 110.2788)", default="").strip()
    values["KKN_LOCATION_RADIUS_METERS"] = Prompt.ask("Random jitter radius (meters)", default="50").strip()
    values["USERNAMES"] = Prompt.ask(
      "Comma-separated usernames to check in", default=values["SIMASTER_USERNAME"]
    ).strip()
  elif mode == "multi":
    loc_path = Path("locations.yaml")
    if not loc_path.exists() and Confirm.ask("Create starter `locations.yaml` from `locations.example.yaml`?", default=True):
      example_loc = Path("locations.example.yaml")
      if example_loc.exists():
        loc_path.write_text(example_loc.read_text(encoding="utf-8"), encoding="utf-8")
        print_log("Created `locations.yaml` — remember to edit it with your real sites and usernames!", "SUCCESS")

  ai_choice = Prompt.ask(
    "AI provider for logbook drafting (optional)",
    choices=["none", "gemini", "openai", "ollama"],
    default="none",
  )
  if ai_choice == "none":
    values["AI_PROVIDER"] = "none"
  elif ai_choice == "gemini":
    values["AI_PROVIDER"] = "gemini"
    values["GEMINI_API_KEY"] = Prompt.ask("GEMINI_API_KEY", password=True, default="")
  elif ai_choice == "openai":
    values["AI_PROVIDER"] = "openai"
    values["OPENAI_BASE_URL"] = Prompt.ask(
      "OPENAI_BASE_URL (works with OpenAI, Groq, OpenRouter, DeepSeek, LM Studio)",
      default="https://api.openai.com/v1",
    ).strip()
    values["OPENAI_API_KEY"] = Prompt.ask("OPENAI_API_KEY (leave blank for local servers)", password=True, default="")
    values["OPENAI_MODEL"] = Prompt.ask("OPENAI_MODEL", default="gpt-4o-mini").strip()
  elif ai_choice == "ollama":
    values["AI_PROVIDER"] = "ollama"
    values["OLLAMA_BASE_URL"] = Prompt.ask("OLLAMA_BASE_URL", default="http://localhost:11434").strip()
    values["OLLAMA_API_KEY"] = Prompt.ask("OLLAMA_API_KEY (leave blank for local Ollama)", password=True, default="")
    values["OLLAMA_MODEL"] = Prompt.ask("OLLAMA_MODEL", default="qwen3.5:397b").strip()

  creds_path = Path("credentials.json")
  if not creds_path.exists() and Confirm.ask(
    "Create `credentials.json` template (only needed for group reports / --proker_presensi)?", default=False
  ):
    creds_path.write_text(
      json.dumps({values["SIMASTER_USERNAME"]: values["SIMASTER_PASSWORD"]}, indent=2) + "\n",
      encoding="utf-8",
    )
    if not is_windows():
      try:
        os.chmod(creds_path, 0o600)
      except OSError:
        pass
    print_log("Created `credentials.json`.", "SUCCESS")

  _write_env_file(values, env_path)
  load_dotenv(override=True)
  print_log("Saved `.env` successfully!", "SUCCESS")
  console.print()
  return run_doctor()
