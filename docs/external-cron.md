# External job schedule

The app runs scheduled jobs with APScheduler. Keep that setting enabled on one
server that stays online. If the server sleeps or scales to zero, disable the
app scheduler and use an external service.

```env
SCHEDULER_ENABLED=false
```

Each job endpoint requires the admin key and returns `202`:

```powershell
curl.exe -X POST "$env:NETWATCH_BASE_URL/api/v1/admin/jobs/scoring/run" -H "X-Admin-Key: $env:NETWATCH_ADMIN_KEY"
curl.exe -X POST "$env:NETWATCH_BASE_URL/api/v1/admin/jobs/ncc/run" -H "X-Admin-Key: $env:NETWATCH_ADMIN_KEY"
curl.exe -X POST "$env:NETWATCH_BASE_URL/api/v1/admin/jobs/towers/run" -H "X-Admin-Key: $env:NETWATCH_ADMIN_KEY"
curl.exe -X POST "$env:NETWATCH_BASE_URL/api/v1/admin/jobs/retention/run" -H "X-Admin-Key: $env:NETWATCH_ADMIN_KEY"
```

## Schedule

| Job | Run time |
| --- | --- |
| Scoring | Every 15 minutes |
| NCC status | Hourly, at minute 5 |
| Tower data | Sunday at 02:00 Lagos time |
| Retention | Daily at 03:15 Lagos time |

The tower job can make up to 700 OpenCellID requests. Keep within the daily
limit on your account. The retention job removes raw reports older than 90 days.

## Options

GitHub Actions can call these endpoints on a schedule. Store the base URL and
admin key as repository secrets. Scheduled actions can run late and may stop
after a repository has had no activity, so check that each job still runs.

Cron job services can also send a `POST` request with the `X-Admin-Key` header.
Create a separate schedule for the tower job so it does not delay other jobs.

You can run a job from the server without HTTP:

```powershell
python -m scripts.run_job scoring
python -m scripts.run_job ncc
python -m scripts.run_job towers
python -m scripts.run_job retention
```

Avoid running a manual job at the same time as the app scheduler. Both can
write to the same SQLite database.
