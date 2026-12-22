import asyncio
import json
import os
import random
import time
from contextlib import nullcontext
from datetime import datetime
from pathlib import Path
from typing import Callable

import httpx
import requests
from rich import box
from rich.prompt import Confirm, Prompt
from rich.table import Table

from datatypes import CheckInPayload, OAuthResponse, RequestHeader
from ui.tui import console, print_log
from utils.common import env_bool, env_float, env_int, generate_random_points, get_usernames
from utils.locations import Location, build_payload_for_location, load_location_config, resolve_location
from utils.logger import get_logger
from utils.oauth import OAuthClient

log = get_logger("attendance")


class TokenExpiredError(Exception):
  """Raised when SIMASTER returns 401 TOKEN_EXPIRED so callers can refresh and retry."""


BASE_URL = "https://api.simaster.ugm.ac.id/vnext/v1/checkpoint"


def _get_oauth_config() -> tuple[str, str, str]:
  return (
    os.getenv("SIMASTER_CLIENT_ID", "").strip(),
    os.getenv("SIMASTER_CLIENT_SECRET", "").strip(),
    os.getenv("SIMASTER_REDIRECT_URI", "id.ac.ugm.student.vnext.simaster://oauth2").strip(),
  )


def _get_result_file() -> Path:
  return Path(os.getenv("REPORT_DIR", "reports")) / "result.json"


def _complete_oauth_flow_with_retry(
  username: str, password: str, max_retries: int | None = None, backoff: float | None = None
) -> OAuthResponse:
  """Run complete_oauth_flow with bounded retries on transient network errors."""
  if max_retries is None:
    max_retries = env_int("OAUTH_MAX_RETRIES", default=3)
  if backoff is None:
    backoff = env_float("OAUTH_RETRY_BACKOFF", default=2.0)

  client_id, client_secret, redirect_uri = _get_oauth_config()
  if not client_id or not client_secret:
    return {
      "success": False,
      "step": "config",
      "error": (
        "SIMASTER_CLIENT_ID and SIMASTER_CLIENT_SECRET are not set in .env. "
        "Run `python src/main.py --setup` or check `.env.example`."
      ),
    }

  last_result: OAuthResponse = {"success": False, "step": "init", "error": "no attempt made"}
  for attempt in range(1, max_retries + 1):
    client = OAuthClient(client_id, client_secret, redirect_uri)
    try:
      result = client.complete_oauth_flow(username, password)
    except requests.exceptions.RequestError as e:
      result = {"success": False, "step": "exception", "error": repr(e)}
    except Exception as e:
      result = {"success": False, "step": "exception", "error": repr(e)}

    if result.get("success"):
      if attempt > 1:
        log.info("OAuth flow succeeded on attempt %d/%d", attempt, max_retries)
      return result

    last_result = result
    step = result.get("step", "?")
    err = result.get("error", "")
    if attempt < max_retries:
      delay = backoff**attempt
      log.warning(
        "OAuth attempt %d/%d failed at step=%s: %s — retrying in %.1fs", attempt, max_retries, step, err, delay
      )
      time.sleep(delay)
    else:
      log.error("OAuth flow failed after %d attempts at step=%s: %s", max_retries, step, err)

  return last_result


async def check_in_async(
  username: str,
  data: CheckInPayload,
  client: httpx.AsyncClient | None = None,
  headless: bool = False,
) -> bool:
  header: RequestHeader = {
    "Content-type": "application/json",
    "Accept": "application/json",
    "Authorization": f"Bearer {data.access_token}",
  }

  owns_client = client is None
  http_client = client or httpx.AsyncClient(follow_redirects=True, timeout=30.0)

  try:
    random_lat, random_long = generate_random_points(data.latitude, data.longitude, data.radius)
    params = {"lat": random_lat, "long": random_long}
    full_url = f"{BASE_URL}/checkin/{username}/{data.qr_value}"

    status_ctx = (
      nullcontext()
      if headless
      else console.status(f"[blue]Checking in for [#89dceb]{username}[/]...", spinner="dots", spinner_style="#89dceb")
    )
    with status_ctx as status:
      if status is not None:
        status.update(f"[blue]Generated random point: [yellow]([#fab387]{random_lat}[#89dceb],[/] {random_long}[/])[/]")
        status.update("[blue]Hitting the endpoint....")
      try:
        resp = await http_client.post(full_url, params=params, headers=header)
      except Exception as e:
        print_log(f"Request Error: {e}", "ERROR")
        log.error("Check-in request failed for %s: %s", username, e)
        return False
  finally:
    if owns_client:
      await http_client.aclose()

  final_url = str(resp.url).lower()
  body = resp.text or ""
  is_notfound = resp.status_code == 200 and ("notfound" in final_url or "page not found" in body.lower())
  is_success = resp.status_code == 200 and not is_notfound

  if is_success:
    print_log(f"Succesfully checked-in as [bold #89dceb]{username}[/]!", "SUCCESS")
    log.info("Checked in successfully as %s", username)
    return True

  print_log(f"Status Code {resp.status_code}", "ERROR")
  log.error("Check-in for %s returned status %s (final_url=%s): %s", username, resp.status_code, final_url[:120], body[:200])

  if resp.status_code == 401 and "TOKEN_EXPIRED" in body:
    raise TokenExpiredError(f"Token expired for {username}")

  if is_notfound:
    print_log(f"[red]{username} likely invalid username or checkpoint QR not found[/]")
    log.error("Check-in failed for %s: redirected to notfound page", username)
  return False


def check_in(username: str, data: CheckInPayload) -> bool:
  return asyncio.run(check_in_async(username, data))


async def check_active_session(
  username: str,
  access_token: str,
  client: httpx.AsyncClient | None = None,
):
  header: RequestHeader = {
    "Content-type": "application/json",
    "Accept": "application/json",
    "Authorization": f"Bearer {access_token}",
  }

  url = f"{BASE_URL}/get_active_session/{username}"
  owns_client = client is None
  http_client = client or httpx.AsyncClient(timeout=15.0)
  try:
    resp = await http_client.get(url, headers=header)
  except httpx.RequestError as e:
    log.warning("active_session check failed for %s: %s — proceeding", username, e)
    return None
  finally:
    if owns_client:
      await http_client.aclose()

  if resp.status_code == 200:
    try:
      data = resp.json()
    except ValueError:
      log.warning("active_session returned non-JSON 200 for %s: %s", username, resp.text[:120])
      return None
    log_id = data.get("check_point_log_id")
    if log_id is None:
      return None
    return {
      "id": log_id,
      "location": data.get("check_point_nama"),
      "time": data.get("check_point_log_check_in"),
    }

  if resp.status_code == 401 and "TOKEN_EXPIRED" in resp.text:
    raise TokenExpiredError(f"Token expired during active_session check for {username}")

  return None


async def _is_already_checked_in(
  username: str,
  access_token: str,
  client: httpx.AsyncClient | None = None,
) -> bool:
  """Idempotency check: skip check-in if the user has an active session today."""
  try:
    return (await check_active_session(username, access_token, client=client)) is not None
  except TokenExpiredError:
    raise
  except Exception as e:
    log.warning("Idempotency check failed for %s: %s — proceeding with check-in", username, e)
    return False


def _write_result_json(results: list[dict]):
  result_file = _get_result_file()
  try:
    result_file.parent.mkdir(parents=True, exist_ok=True)
    with open(result_file, "w", encoding="utf-8") as f:
      json.dump({"generated_at": datetime.now().isoformat(), "results": results}, f, indent=2, ensure_ascii=False)
    log.info("result.json written to %s (%d users)", result_file, len(results))
  except Exception as e:
    log.error("Failed to write result.json: %s", e)


def _print_summary(results: list[dict]):
  table = Table(box=box.ROUNDED, title="Attendance Run Summary")
  table.add_column("User")
  table.add_column("Location")
  table.add_column("Status")
  table.add_column("Detail")

  for r in results:
    status = r["status"]
    if status == "checked_in":
      icon = "[green]✓ checked_in[/]"
    elif status == "skipped":
      icon = "[yellow]– skipped[/]"
    elif status == "would_check_in":
      icon = "[blue]? would_check_in[/]"
    else:
      icon = "[red]✗ failed[/]"
    table.add_row(r["username"], r.get("location", "—"), icon, r.get("detail", ""))

  console.print(table)


def _resolve_payload(
  user: str,
  default_payload: CheckInPayload,
  locations: dict[str, Location],
  user_locations: dict[str, str],
  default_location: str | None,
) -> tuple[CheckInPayload | None, str]:
  """Return (payload, location_name) for a user."""
  if not locations:
    return default_payload, "default"

  loc = resolve_location(user, locations, user_locations, default_location)
  if loc:
    return build_payload_for_location(loc, default_payload.access_token), loc.name

  return None, "no_location"


async def _handle_attendance_env(
  data: CheckInPayload,
  func: Callable | None = None,
  headless: bool = False,
  idempotent: bool = True,
  dry_run: bool = False,
  verify: bool = False,
  refresh_token_fn: Callable[[], str | None] | None = None,
):
  if headless:
    throttle = env_bool("THROTTLE", default=False)
    shuffle = env_bool("SHUFFLE", default=True)
  else:
    throttle = Confirm.ask("Throttle in between check-in?", default=False)
    shuffle = Confirm.ask("Shuffle the check-in order?", default=True)

  locations, user_locations, default_location = load_location_config()

  if user_locations:
    usernames = list(user_locations.keys())
    log.info("Using %d users from locations config", len(usernames))
  else:
    usernames = get_usernames()
    log.info("Using %d users from USERNAMES env", len(usernames))

  if shuffle:
    random.shuffle(usernames)

  if not usernames:
    print_log("No usernames configured (neither locations.yaml nor USERNAMES)", "ERROR")
    return False, []

  if headless and throttle:
    startup_delay = random.uniform(0, 10)
    log.info("Startup throttle: sleeping %.1fs before first check-in", startup_delay)
    await asyncio.sleep(startup_delay)

  length = len(usernames)
  all_ok = True
  results = []

  async with httpx.AsyncClient(follow_redirects=True, timeout=30.0) as http_client:
    for idx, user in enumerate(usernames, 1):
      payload, loc_name = _resolve_payload(user, data, locations, user_locations, default_location)

      if payload is None:
        log.error("No location configured for %s in multi-location mode — skipping", user)
        print_log(f"[red]{user} has no location configured in locations.yaml — skipping[/]", "ERROR")
        results.append(
          {
            "username": user,
            "location": loc_name,
            "status": "failed",
            "attempts": 0,
            "detail": "no location configured in multi-location mode",
          }
        )
        all_ok = False
        continue

      if idempotent:
        already_in = None
        try:
          already_in = await _is_already_checked_in(user, payload.access_token, client=http_client)
        except TokenExpiredError:
          if refresh_token_fn is not None:
            new_token = await asyncio.to_thread(refresh_token_fn)
            if new_token:
              data.access_token = new_token
              payload.access_token = new_token
              log.info("Token refreshed for %s during idempotency check; retrying", user)
              try:
                already_in = await _is_already_checked_in(user, payload.access_token, client=http_client)
              except TokenExpiredError:
                log.warning("Token still expired for %s after refresh; proceeding to check-in", user)
                already_in = False
            else:
              log.warning("Token refresh failed for %s during idempotency check; proceeding to check-in", user)
              already_in = False
          else:
            log.warning("Token expired for %s and no refresh available; proceeding to check-in", user)
            already_in = False

        if already_in:
          print_log(f"[yellow]{user} already has an active session — skipping[/]")
          log.info("Skipped %s (already checked in)", user)
          results.append(
            {
              "username": user,
              "location": loc_name,
              "status": "skipped",
              "attempts": 0,
              "detail": "already has an active session",
            }
          )
          continue

      if dry_run:
        print_log(f"[blue]DRY RUN: would check in {user}@{loc_name}[/]")
        results.append(
          {
            "username": user,
            "location": loc_name,
            "status": "would_check_in",
            "attempts": 0,
            "detail": "dry run — no POST sent",
          }
        )
        continue

      print(f"Checking in for {user}@{loc_name}")
      ok, attempts = await _retry_check_in_async(
        user,
        payload,
        return_attempts=True,
        refresh_token_fn=refresh_token_fn,
        client=http_client,
        headless=headless,
      )
      result = {
        "username": user,
        "location": loc_name,
        "status": "checked_in" if ok else "failed",
        "attempts": attempts,
        "detail": "" if ok else f"failed after {attempts} attempts",
      }

      if verify:
        session = None
        try:
          session = await check_active_session(user, payload.access_token, client=http_client)
        except TokenExpiredError:
          if refresh_token_fn is not None:
            new_token = await asyncio.to_thread(refresh_token_fn)
            if new_token:
              payload.access_token = new_token
              log.info("Token refreshed for %s during verify; retrying active_session", user)
              try:
                session = await check_active_session(user, payload.access_token, client=http_client)
              except TokenExpiredError:
                log.warning("Token still expired for %s after refresh during verify", user)
                session = None
            else:
              log.error("Token refresh failed for %s during verify", user)
          else:
            log.error("Token expired for %s during verify and no refresh available", user)

        if session:
          result["verified"] = True
          result["checked_in_at"] = session["time"]
          result["verified_location"] = session["location"]
        else:
          result["verified"] = False
          result["checked_in_at"] = None
          log.warning("Verify: %s has no active session after check-in", user)

      results.append(result)
      if not ok:
        all_ok = False

      if throttle and idx < length:
        delay = random.uniform(10.0, 30.0) if headless else random.uniform(0.0, 5.0)
        log.info("Throttling %.1fs before next user", delay)
        await asyncio.sleep(delay)

  _print_summary(results)
  _write_result_json(results)
  return all_ok, results


async def _handle_attendance_manual_async(data: CheckInPayload):
  async with httpx.AsyncClient(follow_redirects=True, timeout=30.0) as http_client:
    while True:
      table = Table(box=box.ROUNDED, show_header=False)
      table.add_row("1", "Latitude", str(data.latitude), "Latitude of your KKN location")
      table.add_row("2", "Longitude", str(data.longitude), "Longitude of your KKN location")
      table.add_row("3", "Radius", str(data.radius), "Radius of the randomly generated location")
      table.add_row("4", "QR Value", str(data.qr_value), "QR Value of the checkpoint")
      console.print(table)

      change = Confirm.ask("Do you want to change the location?", default=False)

      if change:
        data.latitude = float(Prompt.ask("Enter new latitude value", default=str(data.latitude)))
        data.longitude = float(Prompt.ask("Enter new longitude value", default=str(data.longitude)))
        data.radius = int(Prompt.ask("Enter new radius value", default=str(data.radius)))
        data.qr_value = int(Prompt.ask("Enter new QR code value", default=str(data.qr_value)))

      username = Prompt.ask("Enter username to check in")
      await _retry_check_in_async(username, data, client=http_client, headless=False)

      if not Confirm.ask("Input another username?", default=False):
        break

  return True, []


async def _retry_check_in_async(
  username: str,
  data: CheckInPayload,
  max_retries: int | None = None,
  backoff: float | None = None,
  return_attempts: bool = False,
  refresh_token_fn: Callable[[], str | None] | None = None,
  client: httpx.AsyncClient | None = None,
  headless: bool = False,
) -> bool | tuple[bool, int]:
  if max_retries is None:
    max_retries = env_int("MAX_RETRIES", default=3)
  if backoff is None:
    backoff = env_float("RETRY_BACKOFF", default=2.0)

  attempt = 1
  while attempt <= max_retries:
    try:
      ok = await check_in_async(username, data, client=client, headless=headless)
    except TokenExpiredError as e:
      log.warning("Token expired mid-run for %s: %s", username, e)
      if refresh_token_fn is not None:
        print_log(f"[yellow]Token expired — refreshing OAuth token for {username}...[/]")
        new_token = await asyncio.to_thread(refresh_token_fn)
        if new_token:
          data.access_token = new_token
          log.info("OAuth token refreshed for %s; retrying same attempt", username)
          continue
        else:
          print_log(f"[red]Token refresh failed for {username}[/]", "ERROR")
          log.error("Token refresh failed for %s", username)
      else:
        print_log(f"[red]Token expired for {username} and no refresh available[/]", "ERROR")
      if attempt < max_retries:
        delay = backoff**attempt
        print_log(f"Check-in attempt {attempt}/{max_retries} failed, retrying in {delay:.1f}s...", "WARN")
        await asyncio.sleep(delay)
      attempt += 1
      continue

    if ok:
      return (True, attempt) if return_attempts else True
    if attempt < max_retries:
      delay = backoff**attempt
      print_log(f"Check-in attempt {attempt}/{max_retries} failed, retrying in {delay:.1f}s...", "WARN")
      await asyncio.sleep(delay)
    attempt += 1

  print_log(f"Check-in for {username} failed after {max_retries} attempts", "ERROR")
  return (False, max_retries) if return_attempts else False


async def handle_attendance_async(
  username: str, password: str, headless: bool = False, dry_run: bool = False, verify: bool = False
) -> bool:
  latitude: float | None = None
  longitude: float | None = None
  radius: int | None = None
  qr_value: int | None = None
  try:
    latitude = float(os.getenv("KKN_LOCATION_LATITUDE", ""))
    longitude = float(os.getenv("KKN_LOCATION_LONGITUDE", ""))
    radius = int(os.getenv("KKN_LOCATION_RADIUS_METERS", "100"))
    qr_value = int(os.getenv("QR_CODE_VALUE", ""))
  except (TypeError, ValueError):
    pass

  locations, _, _ = load_location_config()
  has_locations = bool(locations)

  if (latitude is None or longitude is None or qr_value is None) and not has_locations:
    print_log(
      "Missing location config in `.env` (and no `locations.yaml` found):"
      "\n[#fab387]1[/][#89dceb].[white] KKN_LOCATION_LATITUDE[/]:[/] [yellow]float[/]"
      "\n[#fab387]2[/][#89dceb].[white] KKN_LOCATION_LONGITUDE[/]:[/] [yellow]float[/]"
      "\n[#fab387]3[/][#89dceb].[white] QR_CODE_VALUE[/]:[/] [yellow]int[/]"
      "\n[yellow]Or create `locations.yaml`, or run `python src/main.py --setup`.[/]"
    )
    return False

  login_result = await asyncio.to_thread(_complete_oauth_flow_with_retry, username, password)

  if not login_result["success"]:
    print_log(f"({login_result['step']}) {login_result['error']}", "ERROR")
    return False

  if not (access_token := login_result["access_token"]):
    print_log("No access token found!", "ERROR")
    return False

  print_log("Successfully logged in via [#89dceb]oauth.ugm.ac.id[/]!", "SUCCESS")
  log.info("OAuth login successful for %s", username)

  def _refresh_token_fn() -> str | None:
    log.info("OAuth token expired — re-running full OAuth flow for %s", username)
    try:
      fresh_result = _complete_oauth_flow_with_retry(username, password)
      if fresh_result["success"] and fresh_result.get("access_token"):
        log.info("OAuth re-login successful; new token obtained")
        return fresh_result["access_token"]
      log.error("OAuth re-login failed at step %s: %s", fresh_result.get("step"), fresh_result.get("error"))
      return None
    except Exception as e:
      log.error("OAuth re-login raised: %s", e)
      return None

  data = CheckInPayload(
    access_token=access_token,
    qr_value=qr_value or 0,
    latitude=latitude or 0.0,
    longitude=longitude or 0.0,
    radius=radius or 100,
  )

  if headless:
    is_manual = False
    idempotent = env_bool("IDEMPOTENT", default=True)
  else:
    is_manual = Confirm.ask("Do you want to input usernames manually?", default=False)
    idempotent = env_bool("IDEMPOTENT", default=True)

  if is_manual:
    ok, _ = await _handle_attendance_manual_async(data)
    return ok

  ok, _ = await _handle_attendance_env(
    data,
    headless=headless,
    idempotent=idempotent,
    dry_run=dry_run,
    verify=verify,
    refresh_token_fn=_refresh_token_fn,
  )
  return ok


def handle_attendance(
  username: str, password: str, headless: bool = False, dry_run: bool = False, verify: bool = False
) -> bool:
  return asyncio.run(
    handle_attendance_async(username, password, headless=headless, dry_run=dry_run, verify=verify)
  )


async def handle_check_status(username: str, password: str) -> bool:
  login_result = await asyncio.to_thread(_complete_oauth_flow_with_retry, username, password)

  if not login_result["success"]:
    print_log(f"({login_result['step']}): {login_result['error']}", "ERROR")
    return False

  access_token = login_result["access_token"]
  print("Login successful!")
  log.info("OAuth login successful for status check")
  assert type(access_token) is str

  def _refresh_status_token() -> str | None:
    log.info("OAuth token expired during status check — re-running OAuth flow for %s", username)
    try:
      fresh_result = _complete_oauth_flow_with_retry(username, password)
      if fresh_result["success"] and fresh_result.get("access_token"):
        log.info("OAuth re-login successful; new token obtained")
        return fresh_result["access_token"]
      log.error("OAuth re-login failed at step %s: %s", fresh_result.get("step"), fresh_result.get("error"))
      return None
    except Exception as e:
      log.error("OAuth re-login raised: %s", e)
      return None

  _, user_locations, _ = load_location_config()
  usernames = list(user_locations.keys()) if user_locations else get_usernames()
  if not usernames:
    print_log("No usernames configured (set USERNAMES in .env or user_locations in locations.yaml)", "ERROR")
    return False

  async with httpx.AsyncClient(timeout=15.0) as http_client:
    for user in usernames:
      print(f"Checking status for {user}")
      current_token = access_token
      while True:
        try:
          data = await check_active_session(user, current_token, client=http_client)
          break
        except TokenExpiredError:
          new_token = await asyncio.to_thread(_refresh_status_token)
          if not new_token:
            print_log(f"[red]Token expired for {user} and refresh failed[/]", "ERROR")
            data = None
            break
          access_token = new_token
          current_token = new_token

      if not data:
        print(f"User {user} haven't checked-in")
        continue

      print(f"ID: {data['id']}\nLocation: {data['location']}\nCheck-in time: {data['time']}")

  return True
