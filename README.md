# KKN Automation (SIMASTER CLI)

A CLI & TUI tool to take the pain out of KKN-PPM UGM admin on SIMASTER:

- **Interactive TUI** — view your programs & recorded hours, add/edit logbook entries & sub-entries, pick group members (*anggota*), and post logbook attendance.
- **Daily check-in (`-s`)** — submit VNEXT checkpoint attendance for yourself or your whole unit (supports multiple desa/locations via `locations.yaml`).
- **Proker presensi (`--proker_presensi`)** — batch-post attendance for unattended logbook sub-entries across your group.
- **Reports (`-r` / `--group_report`)** — export HTML, ICS calendar, and PDF reports (plus optional AI narrative and Google Drive upload).

![app](./assets/app.jpeg)

## Table of Contents

- [TL;DR](#tldr)
- [Prerequisites](#prerequisites)
- [Which setup do you need?](#which-setup-do-you-need)
- [Quick Start](#quick-start)
  - [Windows (PowerShell)](#windows-powershell)
  - [WSL, Linux, and macOS](#wsl-linux-and-macos)
  - [Setup wizard (`--setup` / `--doctor`)](#2-run-the-setup-wizard)
  - [Running the app & CLI flags](#3-run-the-app)
- [Configuration Details](#configuration-details)
  - [Multi-location check-in (`locations.yaml`)](#multi-location-check-in-locationsyaml)
  - [Group credentials (`credentials.json`)](#group-credentials-credentialsjson-or-simaster_credentials)
  - [Getting Client ID, Client Secret, and QR Value](#getting-client-id-client-secret-and-qr-value)
  - [Using AI providers (optional)](#using-ai-providers-optional)
- [Automating Daily Runs](#automating-daily-runs)
- [Troubleshooting](#troubleshooting)
- [Limitations](#limitations)

---

## TL;DR

1. **Clone & install**
   ```bash
   git clone https://github.com/davinjason09/kkn-automation
   cd kkn-automation
   uv sync   # or: python -m venv .venv && pip install -r requirements.txt
   ```
2. **Grab your config / env**
   - Run `uv run python src/main.py --setup` *(or copy `.env.example` to `.env`)* and enter your `SIMASTER_USERNAME` & `SIMASTER_PASSWORD`.
   - If you want **daily check-in (`-s` / `-c`)**, ask the repo owner/maintainer for `SIMASTER_CLIENT_ID` & `SIMASTER_CLIENT_SECRET` (and get your site's `QR_CODE_VALUE` + coordinates, or set up `locations.yaml`).
3. **Verify your setup**
   ```bash
   uv run python src/main.py --doctor
   ```
4. **Run it**
   ```bash
   # Interactive menu (logbooks, hours, attendance, reports)
   uv run python src/main.py

   # Or dry-run daily check-in safely without posting
   uv run python src/main.py -s --headless --dry_run
   ```

---

## Prerequisites

- **Python 3.12+** (Windows, WSL, Linux, or macOS)
- **Git**
- **[`uv`](https://docs.astral.sh/uv/)** *(recommended)* or standard `pip` + `venv`
- **Active UGM SIMASTER account** (`SIMASTER_USERNAME` & `SIMASTER_PASSWORD`)
- *(Optional, for PDF export on Windows)* GTK/Pango runtime libraries for WeasyPrint — if skipped, HTML and ICS reports still generate normally

---

## Which setup do you need?

You don't have to configure everything upfront. Pick the level you actually use:

| Goal | What you need |
|---|---|
| **Just manage logbooks (TUI)** | `SIMASTER_USERNAME` + `SIMASTER_PASSWORD` |
| **Daily check-in (`-s` / `-c`)** | Above + `SIMASTER_CLIENT_ID`, `SIMASTER_CLIENT_SECRET`, and either `locations.yaml` or `QR_CODE_VALUE` + coordinates |
| **Group reports / batch proker presensi** | Above + `credentials.json` (or `SIMASTER_CREDENTIALS`) |
| **AI drafting & narrative (optional)** | `GEMINI_API_KEY`, `OPENAI_*` (any OpenAI-compatible API), or `OLLAMA_*` |
| **Google Drive upload (optional)** | `GDRIVE_SERVICE_ACCOUNT_JSON` + `GDRIVE_FOLDER_ID` |

> **Security note:** Never commit `.env`, `credentials.json`, or `locations.yaml`. They are already in `.gitignore`—only commit `.example` templates.

---

## Quick Start

### 1. Clone & install dependencies

Make sure you have the [Prerequisites](#prerequisites) installed first.

#### Windows (PowerShell)

```powershell
git clone https://github.com/davinjason09/kkn-automation
cd kkn-automation

# Option A: using uv (recommended)
uv sync

# Option B: using standard venv + pip
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

> **Windows tip:** Use **Windows Terminal** (or modern PowerShell) for clean colors and Unicode symbols. If you want PDF export on Windows, WeasyPrint needs GTK/Pango runtime libraries; without them, HTML and ICS reports still generate fine and PDF export is safely skipped.

#### WSL, Linux, and macOS

> **WSL tip:** Clone the repo inside your Linux home folder (`~/kkn-automation`), **not** `/mnt/c/...`. Running Python virtualenvs on `/mnt/c` is noticeably slower.

```bash
git clone https://github.com/davinjason09/kkn-automation
cd kkn-automation

# Option A: using uv (recommended)
uv sync

# Option B: using standard venv + pip
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

---

### 2. Run the setup wizard

Instead of editing `.env` blind, run the built-in setup wizard:

```bash
# With uv
uv run python src/main.py --setup

# Or with activated .venv
python src/main.py --setup
```

It asks only for the mode you want (`tui`, `single`, or `multi`), writes `.env` (and optional `locations.yaml` / `credentials.json`), and runs a quick health check.

You can re-run the health check anytime without changing files:

```bash
python src/main.py --doctor
```

Prefer manual setup? Copy the example files instead:

- `.env.example` -> `.env`
- `locations.example.yaml` -> `locations.yaml` *(optional, for multi-site groups)*
- `credentials.json.example` -> `credentials.json` *(optional, for group reports / `--proker_presensi`)*

---

### 3. Run the app

Launch the interactive TUI:

```bash
python src/main.py
```

Or run headless CLI commands:

```bash
# Dry run first (safe — validates login + locations without posting check-in)
python src/main.py -s --headless --dry_run

# Daily check-in + verify active session
python src/main.py -s --headless --verify

# Check who has checked in today
python src/main.py -c

# Generate your own report (HTML + ICS + PDF)
python src/main.py -r --headless

# Group proker presensi + group summary report
python src/main.py --proker_presensi --group_report --headless
```

### CLI flags

```text
options:
  -s, --submit          Submit daily checkpoint attendance
  -c, --check           Check active session status for configured users
  -r, --report          Generate attendance report (ICS + HTML + PDF)
      --headless        Non-interactive mode (reads config from env/.env)
      --dry_run         Validate login and locations without sending check-in POST
      --verify          After --submit, verify each user's active session
      --group_report    Generate per-user + group summary reports (uses SIMASTER_CREDENTIALS / credentials.json)
      --proker_presensi Post logbook attendance for unattended sub-entries (uses SIMASTER_CREDENTIALS / credentials.json)
      --setup           Interactive wizard to create .env and starter config files
      --doctor          Check OS, dependencies, and config readiness
  -h, --help            Show help and exit
```

---

## Configuration Details

### Multi-location check-in (`locations.yaml`)

If your KKN group is split across multiple sub-units/desa, copy [`locations.example.yaml`](./locations.example.yaml) to `locations.yaml`:

```yaml
locations:
  desa_a:
    qr_value: 11111
    latitude: -7.930000
    longitude: 110.270000
    radius: 50
  desa_b:
    qr_value: 22222
    latitude: -7.950000
    longitude: 110.300000
    radius: 50

user_locations:
  alice.ugm: desa_a
  bob.ugm: desa_b

default_location: desa_a
```

- When `locations.yaml` exists, `user_locations` decides who gets checked in and where.
- Anyone missing from `user_locations` uses `default_location` (if set), or is marked failed if no default exists—never silently checked into the wrong site.
- If `locations.yaml` is absent, the tool falls back to `QR_CODE_VALUE`, `KKN_LOCATION_*`, and `USERNAMES` in `.env`.

### Group credentials (`credentials.json` or `SIMASTER_CREDENTIALS`)

Daily checkpoint attendance (`-s`) only needs **one** operator account (`SIMASTER_USERNAME` + `SIMASTER_PASSWORD`) because the checkpoint API accepts other usernames with a valid token.

Logbook actions (`--proker_presensi`, `--group_report`, TUI menu `9`), however, are per-session on SIMASTER—so each member needs their own password in:

- **Local:** `credentials.json` (see [`credentials.json.example`](./credentials.json.example))
- **CI / GitHub Actions:** `SIMASTER_CREDENTIALS` secret as JSON: `{"alice":"pass1","bob":"pass2"}`

Users with empty passwords (`""`) are automatically skipped.

### Getting Client ID, Client Secret, and QR Value

- `SIMASTER_CLIENT_ID` & `SIMASTER_CLIENT_SECRET` are the OAuth2 client credentials for the SIMASTER VNEXT mobile app (only required for `-s` / `-c`). Ask the repo owner/maintainer—or a teammate who already has it set up—for these values, and keep them in your local `.env` or GitHub Secrets (never commit them). If you only use the TUI logbook, `--proker_presensi`, or reports, you can leave them blank.
- `QR_CODE_VALUE` is the numeric checkpoint ID from your KKN site's QR code.

### Using AI providers (optional)

AI is only used if you want help drafting logbook descriptions/results (TUI option 4) or adding a summary narrative to reports (`-r`). If you skip it, everything else works normally.

You can use **any OpenAI-compatible API**, **Google Gemini**, or **Ollama**:

| Provider | `.env` settings |
|---|---|
| **Google Gemini** | `AI_PROVIDER=gemini`, `GEMINI_API_KEY=...`, `GEMINI_MODEL=gemini-3-flash-preview` |
| **OpenAI** | `AI_PROVIDER=openai`, `OPENAI_BASE_URL=https://api.openai.com/v1`, `OPENAI_API_KEY=...`, `OPENAI_MODEL=gpt-4o-mini` |
| **Groq** | `AI_PROVIDER=openai`, `OPENAI_BASE_URL=https://api.groq.com/openai/v1`, `OPENAI_API_KEY=...`, `OPENAI_MODEL=llama-3.3-70b-versatile` |
| **OpenRouter** | `AI_PROVIDER=openai`, `OPENAI_BASE_URL=https://openrouter.ai/api/v1`, `OPENAI_API_KEY=...`, `OPENAI_MODEL=openai/gpt-4o-mini` |
| **DeepSeek** | `AI_PROVIDER=openai`, `OPENAI_BASE_URL=https://api.deepseek.com/v1`, `OPENAI_API_KEY=...`, `OPENAI_MODEL=deepseek-chat` |
| **LM Studio / Local** | `AI_PROVIDER=openai`, `OPENAI_BASE_URL=http://localhost:1234/v1`, `OPENAI_MODEL=your-local-model` |
| **Ollama (Local / Cloud)** | `AI_PROVIDER=ollama`, `OLLAMA_BASE_URL=http://localhost:11434`, `OLLAMA_MODEL=qwen3.5:397b` |

To turn AI off explicitly, set `AI_PROVIDER=none`.

---

## Automating Daily Runs

### Option A: GitHub Actions (cloud — laptop stays off)

Workflows are already included in `.github/workflows/`:

- [`daily-attendance.yml`](./.github/workflows/daily-attendance.yml) — runs at **08:00 WIB** and **20:00 WIB** daily (`-s --headless --verify`).
- [`proker-presensi.yml`](./.github/workflows/proker-presensi.yml) — runs at **22:00 WIB** and **23:00 WIB** (`time_aware` mode).
- [`proker-presensi-today.yml`](./.github/workflows/proker-presensi-today.yml) — runs at **08:00 WIB** when repo variable `PRESENSI_FILTER_MODE=today`.

To set it up on your fork:

1. Fork this repository (**keep your fork private** if you ever worry about exposing metadata, and never commit secrets).
2. Go to **Settings -> Secrets and variables -> Actions**:
   - **Variables:**
     - `LOCATIONS_YAML` — paste your `locations.yaml` contents
     - `PRESENSI_FILTER_MODE` — `time_aware` (default) or `today`
   - **Secrets:**
     - `SIMASTER_USERNAME`, `SIMASTER_PASSWORD`
     - `SIMASTER_CLIENT_ID`, `SIMASTER_CLIENT_SECRET`
     - `SIMASTER_CREDENTIALS` *(needed for `--proker_presensi` / `--group_report`)*
     - Optional: `GEMINI_API_KEY`, `OLLAMA_API_KEY`, `GDRIVE_SERVICE_ACCOUNT_JSON`, `GDRIVE_FOLDER_ID`
3. Enable Actions in the **Actions** tab and test with **Run workflow**.

### Option B: Windows Task Scheduler

1. Open **Task Scheduler** -> **Create Basic Task**.
2. Set your daily trigger (e.g. `08:00`).
3. Action -> **Start a program**:
   - **Program/script:** `C:\path\to\kkn-automation\.venv\Scripts\python.exe`
   - **Add arguments:** `src\main.py -s --headless --verify`
   - **Start in:** `C:\path\to\kkn-automation`

### Option C: WSL / Linux `cron`

```cron
0 8 * * * cd ~/kkn-automation && .venv/bin/python src/main.py -s --headless --verify >> logs/cron.log 2>&1
```

### Option D: macOS `launchd`

See [`docs/launchd/kkn-attendance.plist`](./docs/launchd/kkn-attendance.plist): replace the placeholder paths, copy to `~/Library/LaunchAgents/`, and run `launchctl load ~/Library/LaunchAgents/com.vityasyyy.kkn-attendance.plist`.

---

## Troubleshooting

- **`SIMASTER_CLIENT_ID and SIMASTER_CLIENT_SECRET are not set`**
  You tried `-s` or `-c` without OAuth credentials in `.env`. Run `python src/main.py --setup` or fill them in `.env`. (TUI logbook features work without them.)
- **PDF export skipped on Windows / minimal Linux**
  WeasyPrint requires system GTK/Pango libraries. Your `.html` and `.ics` reports are still saved in `reports/`.
- **Check-in fails with "Page Not Found" or wrong location**
  Run `python src/main.py -s --headless --dry_run` to verify which site each username maps to, and double-check `QR_CODE_VALUE` and spelling of usernames.
- **Need to verify your setup?**
  Run `python src/main.py --doctor`.

---

## Limitations

- Adding/editing logbook entries and sub-entries works, though multi-source funding still defaults to a single source (edit in SIMASTER web if you use multiple).
- Photo/image upload is not supported (SIMASTER's upload endpoint isn't implemented here).
