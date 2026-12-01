# Project instructions

This file guides changes to NetWatch Lagos. User instructions take priority.

## Product

NetWatch Lagos lets people report and check mobile network problems in Lagos. The carriers are MTN, Airtel, Glo and T2. Reports must distinguish recurring weak areas from recent problems and official NCC incidents.

Do not add accounts, maps, route checks, alerts, WhatsApp, SMS, social listening or other cities without a direct request.

## Stack

1. Python 3.11 or later, FastAPI and Uvicorn.
2. SQLAlchemy with SQLite and aiosqlite.
3. APScheduler in the app process.
4. Static HTML, CSS and plain JavaScript.
5. Telegram Bot API through httpx.
6. pytest and pytest asyncio. Tests use fixtures and make no live service calls.

Keep one database and use the existing services from web and Telegram routes. Read `architecture.md`, `style.md` and `taste.md` before changing their areas.

## Product rules

1. Reporting and checking require no account.
2. A report stores no name, phone number or email.
3. Coordinates are rounded to three decimal places.
4. Fewer than three observations means an unknown risk level. Reports of working service count as observations.
5. Seed data is labelled and never mixed with real reports in a result.
6. External service failures must not stop reporting or checking.
7. Do not add a dependency without a clear need and an affordable source.
8. Do not store secrets in the repository.

## Carriers and location

Carrier configuration is in `app/config.py`. T2 is the display name for 9mobile. Keep 9mobile as an alias. MCC is 621. MNC values are 20 for Airtel, 30 for MTN, 50 for Glo and 60 for T2.

The Lagos bounds are 6.3553 to 6.7027 north and 3.0982 to 3.7244 east. Reject nonfinite or out of bounds coordinates, invalid carriers or issues, future times and reports older than 24 hours.

Resolve common areas through the local gazetteer first. Fuzzy matching must not match a two letter query. Use Nominatim only as a rate limited fallback and cache results and misses.

## Scoring

Reports inside the 30 day window use:

```text
weight = 2 ** (-age_hours / 24)
score = 100 * problem_report_weight / all_report_weight
```

The score is the time weighted share of reports that describe a problem. Fewer than three observations means `risk_level="unknown"` and `classification="unknown"` in the public result. Structural classification uses problem reports across at least three ISO weeks. A recent burst or matching active incident means temporary. When all reports say service was working, use `classification="mostly_working"`. Show an official incident separately. Confidence depends on observation count and date spread. Update tests and `architecture.md` if these rules change.

Tower records provide context only. Their presence does not prove service. Their absence does not prove a coverage gap.

## External sources and jobs

1. Read NCC status history hourly. On failure, keep the last saved incidents.
2. OpenCellID ingestion requires a key and `OPENCELLID_API_ACCESS_APPROVED=true`. Keep it disabled until access is confirmed. Respect the daily credit allowance. Prefer downloads for larger imports.
3. Score every 15 minutes.
4. Refresh towers weekly when access is approved.
5. Remove expired reports and cache records daily.

Every job must record `running`, then `success`, `partial`, `error` or `skipped`. Jobs must be safe to run again. Keep old data after a source failure.

## Privacy and abuse

Use a rotating HMAC hash for report limits and duplicate checks. Do not log raw IP addresses, browser details, Telegram identifiers, precise coordinates or hashes. Public APIs show aggregates only.

Allow five reports per hash per hour. Reject another report from the same hash, carrier, grid cell and clock hour. Do not exempt a channel from these checks.

The operator must get advice on the Nigeria Data Protection Act 2023 before public use.

## API contracts

Preserve these endpoints:

1. `POST /api/v1/reports`
2. `GET /api/v1/check`
3. `GET /api/v1/admin/status`
4. `GET /health`

Report channels are `web`, `android`, `telegram`, `whatsapp` and `seed`. The WhatsApp value is reserved and does not enable a WhatsApp integration. Android reports may include optional phone signal readings with the user's submitted observation.

## Checks

Run these commands after changes to application code:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/ -q
.\.venv\Scripts\python.exe -m compileall app scripts
```

Tests must use the temporary database fixture. Do not add live service calls or sleeps over one second.

## Project files

1. `app/` contains the API, services, jobs and bot.
2. `static/` contains the web pages and scripts.
3. `tests/` contains unit and API tests.
4. `scripts/` contains seed, job and smoke commands.
5. `README.md` covers setup and operations.
6. `architecture.md` describes data flow and scoring.
7. `prd.md` defines product scope.

## Design skill

For interface design or review, use .agents/skills/apple-design/SKILL.md and its references. Follow the user's request and this project's product rules first.
