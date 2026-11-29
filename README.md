# mcp-leapy

A standalone Model Context Protocol (MCP) server for **Leapmotor** electric vehicles (**B03X**, **B05**, **B10**, as well as **C10** and **T03**), powered directly by [`markoceri/leapmotor-api`](https://github.com/markoceri/leapmotor-api).

Ask your AI assistant natural-language questions about your car:
- *"Where is my Leapmotor parked right now?"*
- *"What's my battery percentage, remaining range, and charging power?"*
- *"How efficient was my B10 over the last 7 days in kWh/100km, and how much went to A/C?"*
- *"Show my AC vs. DC charging history for the past 30 days."*
- *"Are the doors locked and are all tire pressures OK?"*

---

## Features

- **Direct Leapmotor Cloud Connection:** Uses `leapmotor-api` (`AsyncLeapmotorApiClient` + `HemisphereGuard` for West/South GPS coordinates) — no extra database or companion dashboard required.
- **Read-Only by Default:** 9 read-only telemetry & analytics tools, 2 MCP resources, and 2 reusable workflow prompts.
- **Opt-In Remote Controls:** Climate, charging, door locks (with explicit unlock confirmation), and horn/lights locator are only registered when **both** `LEAPMOTOR_ENABLE_CONTROL=true` and `LEAPMOTOR_OPERATION_PASSWORD` (vehicle PIN) are set.
- **Cloud-Friendly TTL Cache:** Caches live vehicle status (default 30s, configurable) so multi-tool assistant queries don't spam the cloud API or wake the car unnecessarily. Pass `force_refresh=true` whenever you need a fresh poll.
- **Dual Transport:** Supports `stdio` (Claude Desktop, Cursor, IDEs) and `streamable-http` (Docker / remote MCP clients with optional Bearer token auth and `/health` endpoint).
- **Offline Mock Mode:** Run with `--mock` or `LEAPMOTOR_MOCK_MODE=true` to test with realistic simulated B10 data before configuring live credentials.

---

## Prerequisites: Leapmotor mTLS Certificates

Leapmotor's cloud API enforces mutual TLS (mTLS) authentication using client app certificates (`app_cert.pem` and `app_key.pem`).

1. Download the certificate files from [`markoceri/leapmotor-certs`](https://github.com/markoceri/leapmotor-certs):
   ```bash
   mkdir -p certs
   # Place app_cert.pem and app_key.pem inside ./certs/
   ```
2. Keep `certs/`, `*.pem`, `*.key`, and `.env` out of version control (already ignored in `.gitignore`).

---

## Installation

Requires **Python 3.12+** (required by `leapmotor-api`).

```bash
# With uv (recommended)
uv sync --extra dev

# Or with pip
pip install -e .
```

Copy `.env.example` to `.env` and fill in your credentials and certificate paths:

```bash
cp .env.example .env
```

---

## Quickstart

### 1. Try Offline Mock Mode (No Credentials Needed)

```bash
mcp-leapy --mock --transport stdio
# or over Streamable HTTP:
mcp-leapy --mock --transport streamable-http --port 8000
```

### 2. Claude Desktop / Cursor / IDE (`stdio`)

Add to your MCP client configuration (e.g. `claude_desktop_config.json`):

```json
{
  "mcpServers": {
    "leapmotor": {
      "command": "uv",
      "args": ["--directory", "/path/to/mcp-leapy", "run", "mcp-leapy"],
      "env": {
        "LEAPMOTOR_USERNAME": "user@example.com",
        "LEAPMOTOR_PASSWORD": "your-password",
        "LEAPMOTOR_APP_CERT_PATH": "/path/to/mcp-leapy/certs/app_cert.pem",
        "LEAPMOTOR_APP_KEY_PATH": "/path/to/mcp-leapy/certs/app_key.pem",
        "LEAPMOTOR_TIMEZONE": "GMT+01:00",
        "LEAPMOTOR_REVERSE_GEOCODE": "true"
      }
    }
  }
}
```

### 3. Self-Hosted Streamable HTTP (Docker / GHCR)

Pre-built multi-architecture (`linux/amd64`, `linux/arm64`) images are published automatically to `ghcr.io/akolk/mcp-leapy`.

Set `MCP_HTTP_AUTH_TOKEN` in `.env` to protect the `/mcp` endpoint with a Bearer token, then run:

```bash
docker compose pull && docker compose up -d
# Or build locally:
# docker compose up -d --build
```

- Health check: `GET http://127.0.0.1:8000/health`
- MCP endpoint: `http://127.0.0.1:8000/mcp` (include header `Authorization: Bearer <MCP_HTTP_AUTH_TOKEN>`)

---

## Available MCP Tools, Resources & Prompts

### Read-Only Tools (Always Enabled)

| Tool | Description |
|---|---|
| `list_vehicles` | List all Leapmotor vehicles linked to the account (VIN, model, nickname, plate). |
| `get_vehicle_overview` | Single-call snapshot of battery SoC, range, charging state, location, odometer, climate, locks, and tires. |
| `get_location` | GPS coordinates, Google Maps / OpenStreetMap links, parked/driving state, speed, odometer, and optional Nominatim street address. |
| `get_charge_status` | Battery SoC, expected & live range, remaining energy (kWh), AC/DC plug detection, charging power (kW), charge plan/limit, and optional schedule details. |
| `get_efficiency_and_consumption` | Driving efficiency (`kWh/100km`, `Wh/km`, `km/kWh`), daily mileage/energy table, driving vs. A/C vs. other energy breakdown, and multi-week efficiency trend. |
| `get_charging_history` | Paginated AC and DC charging sessions over a date window with total kWh, AC/DC split, charging hours, and per-session average power. |
| `get_climate_and_cabin` | Interior/outdoor temps, AC state & target temp, fan level, defrost, and seat/steering/mirror heating. |
| `get_doors_windows_and_tires` | Lock status, doors/trunk, window percentages, TPMS tire pressures (bar & PSI), sentry mode, and ignition state. |
| `get_software_info` | Installed firmware version and pending OTA update details (owner accounts only). |

### Opt-In Remote Control Tools

Enabled **only** when `LEAPMOTOR_ENABLE_CONTROL=true` **and** `LEAPMOTOR_OPERATION_PASSWORD` (your vehicle PIN) are configured:

| Tool | Actions |
|---|---|
| `control_climate` | `ac_on` (optional `target_temp_c` 16–32°C), `ac_off`, `quick_cool`, `quick_heat`, `windshield_defrost`, `steering_wheel_heat_on/off` |
| `control_charging` | `start`, `stop`, `preheat_on/off`, `healthy_charging_on/off`, `set_limit` (50–100%) |
| `control_locks` | `lock`, `unlock` (requires explicit `confirm=true`) |
| `find_vehicle` | Trigger horn & lights vehicle locator |

### Resources & Prompts
- **Resources:** `leapmotor://vehicles` and `leapmotor://vehicles/{vin}/status`
- **Prompts:** `trip_readiness_check` and `weekly_efficiency_report`

---

## Configuration Reference

| Environment Variable | Default | Description |
|---|---|---|
| `LEAPMOTOR_USERNAME` | — | Leapmotor account email/username |
| `LEAPMOTOR_PASSWORD` | — | Leapmotor account password |
| `LEAPMOTOR_APP_CERT_PATH` | — | Path to `app_cert.pem` |
| `LEAPMOTOR_APP_KEY_PATH` | — | Path to `app_key.pem` |
| `LEAPMOTOR_BASE_URL` | EU gateway | Override Leapmotor API gateway URL |
| `LEAPMOTOR_LANGUAGE` | `en-GB` | Preferred API language (also selects OTA release notes) |
| `LEAPMOTOR_DEFAULT_VIN` | Auto | Default VIN when `vin` is omitted (auto-selected if account has 1 car) |
| `LEAPMOTOR_TIMEZONE` | `GMT+00:00` | Timezone for charging history queries (e.g. `GMT+01:00`) |
| `LEAPMOTOR_CACHE_TTL_SECONDS` | `30` | Live status cache TTL (`0` disables caching) |
| `LEAPMOTOR_REVERSE_GEOCODE` | `false` | Opt-in Nominatim reverse geocoding for `get_location` / `get_vehicle_overview` |
| `LEAPMOTOR_ENABLE_CONTROL` | `false` | Opt in to remote vehicle control tools |
| `LEAPMOTOR_OPERATION_PASSWORD` | — | Vehicle PIN required by Leapmotor for remote commands |
| `LEAPMOTOR_MOCK_MODE` | `false` | Use built-in simulated B10 telemetry |
| `MCP_TRANSPORT` | `stdio` | `stdio` or `streamable-http` |
| `MCP_HOST` / `MCP_PORT` | `127.0.0.1` / `8000` | HTTP bind address and port |
| `MCP_HTTP_AUTH_TOKEN` | — | Optional Bearer token for Streamable HTTP |

---

## Model Notes (B03X, B05, B10)

- `leapmotor-api` natively supports `B03X`, `B05`, `B10`, `C10`, and `T03`, mapping signal-based telemetry (used on B10/B05/C10) and named-field telemetry uniformly.
- Some signals (e.g., seat ventilation, sunshade, sentry mode, charge schedules) depend on trim/model and regional gateway; unavailable fields are returned as `null` rather than failing the tool call.
- `get_software_info` requires the primary owner account (Leapmotor returns a permission error for shared accounts).

---

## Development & Testing

```bash
uv run pytest -v
uv run ruff check src tests
uv run mypy src
```
