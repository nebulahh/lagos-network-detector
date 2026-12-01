# NetWatch Lagos

NetWatch Lagos collects reports of mobile network problems and checks them by area and carrier. It covers MTN, Airtel, Glo and T2. No account is needed to report or check.

## Run locally

Use Python 3.12. From PowerShell in this folder:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --no-cache-dir -r requirements.txt
if (!(Test-Path .env)) { Copy-Item .env.example .env }
```

Set `DEMO_MODE=true` in `.env` to use the labelled sample data. Set `REPORTER_HASH_SECRET` and `ADMIN_API_KEY` before public use. Start the app:

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload
```

Open <http://127.0.0.1:8000>. Start a check on the homepage and see its result at `/coverage.html`. Submit reports at `/report.html`, use the operator page at `/admin`, and check liveness at `/health`.

If an old virtual environment is broken, close any process using it and remove that folder before creating it again. Do not create a new environment on top of an existing one.

## What it does

People can report when service is working or report no signal, no data, both, or weak service. Reports include a carrier, area, time and source. Users can report an observation from the past 24 hours.

Checks show nearby reports of working service and problems, the latest report, confidence, risk level and any matching NCC incident. The risk score compares time weighted problem reports with all reports. Fewer than three observations produces an unknown result. Problem reports across three or more weeks are classified as structural. A recent cluster or active incident is classified as temporary.

Demo reports are synthetic and labelled. Real reports replace demo data in checks. Turn demo mode off before collecting real reports.

## Android prototype

The native Android prototype reads the phone's current cellular signal while open. It does not need location permission. The user enters an area and chooses when to submit a report. If Android provides them, the app sends the signal level, dBm value and radio type with that report. Users can also opt in to send one separate signal reading each hour while they use the app. These readings do not claim that service works or fails and do not affect coverage scores.

Reports are stored in Android WorkManager and wait for a usable network. WorkManager retries temporary failures with backoff and keeps work across app restarts. An internet outage means the app cannot reach the server at that moment. It can still save the report on the phone and send it later.

Open the `android` folder in Android Studio and run the `app` configuration on an emulator or Android phone. The default API address is `http://10.0.2.2:8000` for an Android emulator when the FastAPI server runs on the same computer. For a phone on the same network, set the API address to the computer's local address and run Uvicorn with `--host 0.0.0.0`. Keep this prototype on a trusted network. A public deployment must use HTTPS.

The Android app source channel and signal fields are optional. Web and Telegram reports continue to work without them. The operator page shows readings for Android reports.

## Configuration

Settings are in `.env.example`. Copy it to `.env` and set values for your deployment.

1. `REPORTER_HASH_SECRET` creates rotating hashes used to limit repeat reports.
2. `ADMIN_API_KEY` protects the operator page and job triggers. Set it before public use.
3. `DATABASE_URL` defaults to a local SQLite file.
4. `DEMO_MODE` adds labelled sample reports when true.
5. `SCHEDULER_ENABLED` runs scheduled jobs in the app process.
6. `TELEGRAM_BOT_TOKEN` and `TELEGRAM_MODE` enable the optional Telegram bot.
7. `OPENCELLID_API_KEY` and `OPENCELLID_API_ACCESS_APPROVED` control optional tower ingestion. Keep access approval false until OpenCellID confirms that your use is permitted.
8. `NOMINATIM_USER_AGENT` should include a contact address if geocoding is enabled.

The web form and checker work without Telegram, OpenCellID or Nominatim credentials. The NCC job uses its public status page. If an external source fails, the app keeps serving the last saved data.

## Run jobs

Run a job from the command line:

```powershell
.\.venv\Scripts\python.exe -m scripts.run_job scoring
.\.venv\Scripts\python.exe -m scripts.run_job ncc
.\.venv\Scripts\python.exe -m scripts.run_job towers
.\.venv\Scripts\python.exe -m scripts.run_job retention
```

The scheduler runs scoring every 15 minutes, checks NCC hourly, refreshes towers weekly when access is approved, and removes expired records daily. Use one app process when its scheduler is enabled. For another scheduler, set `SCHEDULER_ENABLED=false` and use the protected job endpoints described in [external cron](docs/external-cron.md).

## Telegram

Set `TELEGRAM_BOT_TOKEN` and choose `polling` or `webhook` in `TELEGRAM_MODE`. Polling allows one active update consumer for a bot token. Keep only one polling process running.

## API

1. `POST /api/v1/reports` submits a report.
2. `GET /api/v1/check?area_name=Ikeja&carrier=MTN` checks an area.
3. `GET /api/v1/areas?q=ike` searches area names.
4. `GET /api/v1/meta` returns carrier and service details.
5. `GET /api/v1/incidents` returns active incidents.
6. `GET /api/v1/admin/status` returns counts and job status. It requires `X-Admin-Key` when an admin key is set.
7. `GET /health` checks that the app is running.

## Scoring

Each report loses half its weight every 24 hours. The risk score is the weighted share of observations that report a problem, from zero to 100.

Fewer than three reports does not produce a risk level. Three reports across three separate calendar weeks produce a structural classification. Active matching NCC incidents produce an official outage result. Read [architecture](architecture.md) for the data model and matching rules.

## Data sources

Reports from users are the main source. The NCC status page supplies major incidents. It is public but is not a contracted feed, so its format may change.

OpenCellID supplies community contributed cell records. The current allowance is 1,000 request credits per day, and its guidance recommends downloads for bulk use. The automated API job stays off until access is confirmed. Tower records can be incomplete and do not prove service quality.

The local Lagos area list is used first. Nominatim is a rate limited fallback for unknown areas. The app caches results.

## Tests

```powershell
.\.venv\Scripts\python.exe -m pytest tests/ -q
.\.venv\Scripts\python.exe -m compileall app scripts
```

Tests use local fixtures. They do not call external services.

## Free deployment preview

The Render Blueprint uses the free web service plan and needs a PostgreSQL URL from a database provider. It does not create a Render disk or a Render database. Render's free web service sleeps after 15 minutes without requests, and its local files are erased on restarts and deploys. Keep the database outside Render so reports persist. The app scheduler only runs while the web service is awake, so scheduled updates may be delayed.

1. Create a free PostgreSQL project with a provider such as Neon. Check its current plan and usage limits before creating it. Do not add a payment method or upgrade.
2. In Render, choose **New**, then **Blueprint**, and connect this GitHub repository. Confirm the service plan says **Free** before creating it. Stop if Render asks for payment details or shows a paid plan.
3. When Render asks for `DATABASE_URL`, paste the database provider's PostgreSQL connection URL. Keep it private. The app accepts `postgresql://` URLs with `sslmode=require`.
4. Deploy and open `/health`. Check that it returns `{"status":"ok"}`.

The first deployment needs only `DATABASE_URL`. The Blueprint generates the report hash secret and admin key. Demo data, Telegram, geocoding requests and automated OpenCellID downloads are off by default. Free hosting can sleep, so it is suitable for a preview and may take about a minute to wake. Do not treat this setup as an always available public service.

For local containers, run `docker compose up --build` and retain the mounted database folder.

## Privacy

The app stores approximate coordinates rounded to three decimal places, report details, the source and a rotating hash used for abuse prevention. Raw reports are removed after 90 days. Public checks show totals, not individual reports. The privacy notice is at `/privacy.html`.

Before public use, ask a Nigerian data protection adviser to review the lawful basis, retention period, data controller duties and service providers under the Nigeria Data Protection Act 2023.

## Limits

The area radius can include nearby neighbourhoods. The NCC feed covers major incidents only. OpenCellID is incomplete. Sparse reports produce unknown results.

See [product requirements](prd.md) and [architecture](architecture.md) for scope and design details.
