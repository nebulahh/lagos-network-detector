# Architecture

## Purpose

The app checks mobile network reports by Lagos area and carrier. It distinguishes recurring problems from recent bursts and official NCC incidents. Sparse data produces an unknown result.

## Stack

1. FastAPI and Uvicorn serve the API and static pages.
2. SQLAlchemy and SQLite store reports, areas, incidents, towers and job records.
3. APScheduler runs scoring, ingestion and retention in the app process.
4. HTML, CSS and plain JavaScript provide the web interface.
5. The Telegram bot uses the same report and check services as the web app.

The stack uses one process and one database. SQLite suits an MVP with modest traffic. A deployment with several workers would need a different database and job design.

## Data flow

### Report

The web form or Telegram handler validates the carrier, issue, time and location. The reporting service resolves the area, rounds coordinates, checks the rate limit and duplicate window, creates a rotating reporter hash, then stores the report.

### Check

The checker resolves an area name or uses coordinates. It gathers reports within the configured radius, finds a matching active incident, checks tower records and calculates the result. It does not expose individual reports or reporter hashes.

### Tables

1. `reports` stores the carrier, issue, time, rounded location, area, channel and rotating hash. Android reports may also store the signal level, dBm reading and radio technology when the phone provides them.
2. `signal_observations` stores opted in Android readings separately from user confirmed service reports. This data does not affect coverage scores.
3. `towers` stores cell records from OpenCellID.
4. `incidents` stores NCC outage records.
5. `area_scores` stores materialised scores by grid cell and carrier.
6. `sync_logs` stores job status, counts and errors.
7. `geocode_cache` stores geocoding results and misses.

The source code defines the columns and indexes in `app/models.py`.

## Scoring

Reports inside the 30 day window receive this weight:

```text
weight = 2 ** (-age_hours / 24)
score = 100 * problem_report_weight / all_report_weight
```

The score is the time weighted share of nearby reports that describe a problem. It ranges from zero to 100. Reports of working service count as evidence too. A user sees an unknown risk level until there are at least three observations.

Problem reports across at least three distinct ISO weeks are structural. A recent group is temporary. If all reports say service was working, the result says so. An active incident for the selected carrier and area is an official outage. The incident matcher avoids applying a report for one local area to all of Lagos.

Confidence is insufficient below three reports, low for three or four reports, medium from five reports or a recent group of three, and high from ten reports across seven or more days.

Tower records provide context only. They are community data and do not confirm coverage. If there are no tower records, the app makes no tower claim.

## External data

### NCC

The job reads the public status page history endpoint once an hour. It updates active incidents and resolves incidents that disappear from the feed. On failure, it records an error and keeps the last saved incidents.

The feed is not a contracted API. Its format may change. The parser uses fixtures in tests and does not call the live service during tests.

### OpenCellID

Tower ingestion is off unless both `OPENCELLID_API_KEY` and `OPENCELLID_API_ACCESS_APPROVED=true` are set. The operator must confirm that the access path is permitted. The service publishes a daily credit allowance, but an HTTP request cap does not guarantee a credit cap. Its data download is preferred for larger imports.

The current job tiles Lagos, requests cells, paginates and upserts by cell identifier, MCC and MNC. It records partial results and keeps old tower data when a tile fails. Attribution is shown in the app.

### Geocoding

The local gazetteer handles common Lagos areas first. Nominatim is used only for unresolved names or coordinates. Requests are rate limited and cached. If it is unavailable, known areas still work.

## Jobs

1. Scoring runs every 15 minutes.
2. NCC ingestion runs hourly.
3. Tower ingestion runs weekly when access is approved.
4. Retention runs daily and removes reports older than 90 days and expired cache records.

Each job writes a `sync_logs` row. Jobs can be triggered from the command line or protected admin endpoints. A sleeping host may miss schedules, so use an always running service or an external scheduler.

## Privacy and abuse controls

The app rounds coordinates to three decimal places. It stores no names, phone numbers, raw IP addresses, raw user agent strings or Telegram identifiers. It stores a rotating HMAC hash for rate limits and duplicate checks.

The API validates the Lagos bounds and report time. It allows five reports per hash per hour and rejects repeats from the same carrier, grid cell and clock hour. Public APIs return aggregates only.

Automatic Android readings are opt in, rate limited to 24 per day per rotating hash, and kept apart from user reports. They do not change service scores. Coordinates are resolved from the selected area and rounded before storage. WorkManager keeps queued submissions on the phone and retries when a network is available.

The operator must review the lawful basis, retention period, controller duties and service providers under the Nigeria Data Protection Act 2023 before public use.

## Deployment

Docker Compose runs the app with SQLite on a persistent volume. Run one app process when the built in scheduler is enabled. For external scheduling, disable it and call the protected job endpoints. `/health` is a liveness check and does not contact external services.

## Assumptions and limits

1. An area is represented by a centre and a radius, not a boundary polygon.
2. The Lagos bounds omit Badagry and Epe.
3. NCC publishes major incidents only.
4. OpenCellID has uneven coverage and does not prove service quality.
5. Sparse reports are common until users contribute.
6. A single SQLite process suits validation, not high write volume.

The detailed product scope is in [prd.md](prd.md). Setup and operations are in [README.md](README.md).
