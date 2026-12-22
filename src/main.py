import asyncio
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

# Ensure `src/` is importable even when invoked via console script entrypoint
_SRC_DIR = str(Path(__file__).resolve().parent)
if _SRC_DIR not in sys.path:
  sys.path.insert(0, _SRC_DIR)

# Load `.env` BEFORE importing local modules so any module reading env vars sees `.env` values.
load_dotenv()

from prompt_toolkit import HTML, PromptSession  # noqa: E402
from tap import Tap  # noqa: E402

import actions  # noqa: E402
from ui.tui import clear_previous_line, console, print_choice, print_hours_summary, print_log, print_title, prompt_session  # noqa: E402
from utils.attendance import handle_attendance, handle_attendance_async, handle_check_status  # noqa: E402
from utils.common import async_input, configure_console_encoding, env_bool  # noqa: E402
from utils.kkn import KKN  # noqa: E402
from utils.logger import setup_logging  # noqa: E402
from utils.simaster import Simaster  # noqa: E402


class Parser(Tap):
  submit: bool = False  # Submit your attendance
  check: bool = False  # Check whether if you have logged in or not
  report: bool = False  # Generate attendance report
  headless: bool = False  # Run without interactive prompts (for cron/CI)
  dry_run: bool = False  # Validate everything but skip the final check-in POST
  verify: bool = False  # After submit, verify each user's active session
  group_report: bool = False  # Generate per-user reports for all SIMASTER_CREDENTIALS
  proker_presensi: bool = False  # Post logbook attendance for unattended sub-entries (group)
  setup: bool = False  # Run interactive setup wizard to create .env / config files
  doctor: bool = False  # Check environment, dependencies, and configuration

  def configure(self):
    self.add_argument("-s", "--submit")
    self.add_argument("-c", "--check")
    self.add_argument("-r", "--report")


async def main_async(username: str, password: str):
  simaster_acc = Simaster(username, password)

  if not (session := await simaster_acc.login(verbose=True)):
    return

  kkn_manager = KKN(session, simaster_acc)
  if kkn_manager.loader and not kkn_manager.loader.done():
    with console.status("[blue]Loading KKN programs...[/]", spinner="dots"):
      try:
        await kkn_manager.loader
      except Exception:
        pass

  first = True
  while True:
    print_title() if not first else print()
    first = False

    print_hours_summary(kkn_manager.main_program, kkn_manager.assisted_program)

    print_choice(username)
    choice = await async_input(
      HTML('Enter your choice <delim fg="#89dceb">(<num fg="#fab387">1<dash fg="#89dceb">-</dash>10</num>): </delim>')
    )
    print()

    try:
      if choice == "1":
        await handle_attendance_async(username, password)
      elif choice == "2":
        await actions.show_all_program(kkn_manager)
      elif choice == "3":
        await actions.manage_entry(kkn_manager)
      elif choice == "4":
        await actions.manage_sub_entry(kkn_manager)
      elif choice == "5":
        await actions.handle_unattended_entries(kkn_manager)
      elif choice == "6":
        from utils.report import generate_report_interactive

        await generate_report_interactive(kkn_manager)
      elif choice == "7":
        if result := await actions.change_account():
          await session.aclose()
          simaster_acc, session, kkn_manager = result
          username = simaster_acc.username
          password = simaster_acc.password
      elif choice == "8":
        kkn_manager.start()
        console.print("[blue]Data refresh started in background...")
      elif choice == "9":
        from utils.group_report import show_group_hours

        console.print("[blue]Fetching jam proker for all credentials...")
        await show_group_hours()
      elif choice == "10":
        console.print("[yellow]Exiting...[/]")
        if kkn_manager.loader and not kkn_manager.loader.done():
          kkn_manager.loader.cancel()
        await session.aclose()
        break
      else:
        print_log(f"Invalid Choice ({choice}). Please try again")

      with console.status("Press Enter to return to the main menu...", spinner="dots"):
        await async_input()

      clear_previous_line()
    except (KeyboardInterrupt, asyncio.CancelledError, EOFError):
      print()
      print_log("Action interrupted! returning to Main Menu[#89dceb]...")
      print()


def _prompt_credentials() -> tuple[str, str]:
  username = os.getenv("SIMASTER_USERNAME", "").strip()
  password = os.getenv("SIMASTER_PASSWORD", "")

  if not username:
    if prompt_session is not None:
      username = prompt_session.prompt(HTML('Username<delim fg="#89dceb">:</delim> ')).strip()
    else:
      username = input("Username: ").strip()

  if not password:
    if sys.stdin.isatty():
      password = PromptSession().prompt(HTML('Password<delim fg="#89dceb">:</delim> '), is_password=True)
    else:
      import getpass

      password = getpass.getpass("Password: ")

  return username, password


def main() -> int:
  configure_console_encoding()
  load_dotenv()

  args = Parser().parse_args()
  log = setup_logging(headless=args.headless)

  if args.doctor:
    from utils.setup import run_doctor

    return run_doctor()

  if args.setup:
    from utils.setup import run_setup_wizard

    return run_setup_wizard()

  if not args.headless:
    print_title()
    if not Path(".env").exists() and not os.getenv("SIMASTER_USERNAME"):
      from rich.prompt import Confirm

      if Confirm.ask("No `.env` found. Run the quick setup wizard now?", default=True):
        from utils.setup import run_setup_wizard

        run_setup_wizard()
        if not os.getenv("SIMASTER_USERNAME"):
          return 0

  # --group_report or --proker_presensi alone can use SIMASTER_CREDENTIALS without operator SIMASTER_USERNAME
  needs_operator_login = args.submit or args.check or args.report or args.dry_run or not (args.group_report or args.proker_presensi)
  username, password = ("", "")
  if needs_operator_login:
    if args.headless and (not os.getenv("SIMASTER_USERNAME") or not os.getenv("SIMASTER_PASSWORD")):
      print_log("SIMASTER_USERNAME and SIMASTER_PASSWORD must be set in `.env` or environment in --headless mode.", "ERROR")
      return 1
    username, password = _prompt_credentials()

  try:
    if args.submit:
      ok = handle_attendance(username, password, headless=args.headless, dry_run=args.dry_run, verify=args.verify)
      if args.report:
        _generate_report_headless(username, password)
      if args.group_report:
        _generate_group_report()
      if args.proker_presensi:
        ok_proker = _run_proker_presensi(dry_run=args.dry_run)
        ok = ok and ok_proker
      return 0 if ok else 1
    elif args.check:
      ok = asyncio.run(handle_check_status(username, password))
      return 0 if ok else 1
    elif args.report:
      ok = _generate_report_headless(username, password)
      if args.group_report:
        _generate_group_report()
      return 0 if ok else 1
    elif args.group_report:
      ok = _generate_group_report()
      return 0 if ok else 1
    elif args.proker_presensi:
      ok = _run_proker_presensi(dry_run=args.dry_run)
      return 0 if ok else 1
    elif args.dry_run:
      ok = handle_attendance(username, password, headless=True, dry_run=True, verify=args.verify)
      return 0 if ok else 1
    else:
      asyncio.run(main_async(username, password))
      return 0
  except KeyboardInterrupt:
    print()
    print_log("Program interrupted! Exiting[#89dceb]...")
    return 130
  except Exception as e:
    log.error("Fatal error in main: %s", e, exc_info=True)
    return 1


def _run_proker_presensi(dry_run: bool = False) -> bool:
  try:
    from utils.proker_presensi import handle_proker_presensi

    return asyncio.run(handle_proker_presensi(dry_run=dry_run, throttle=env_bool("THROTTLE", default=True)))
  except Exception as e:
    setup_logging().error("Proker presensi failed: %s", e, exc_info=True)
    return False


def _generate_report_headless(username: str, password: str) -> bool:
  try:
    from utils.report import generate_report_headless

    return asyncio.run(generate_report_headless(username, password))
  except Exception as e:
    setup_logging().error("Report generation failed: %s", e, exc_info=True)
    return False


def _generate_group_report() -> bool:
  try:
    from utils.group_report import generate_group_reports

    return asyncio.run(generate_group_reports())
  except Exception as e:
    setup_logging().error("Group report generation failed: %s", e, exc_info=True)
    return False


if __name__ == "__main__":
  sys.exit(main())
