# Product requirements

## Problem

People in Lagos often lose calls or data in places where they expected service. Carriers do not provide a public area level outage and coverage check. Reports from users can show persistent weak areas as well as recent incidents.

## Users

1. Mobile users who want to check a destination before travelling.
2. Riders, commuters and workers who need to report a problem while moving around Lagos.
3. The operator, who needs to see report volume and job status.

The service must work on a phone, use little data and require no account.

## Scope

The MVP includes:

1. A web form to report normal service, no signal, no data, both, or weak service.
2. A check for one area and one carrier.
3. A local Lagos area list with common aliases and a geocoding fallback.
4. Scores that distinguish recurring problems from recent bursts.
5. NCC outage ingestion, optional OpenCellID tower context and scheduled jobs.
6. A Telegram bot using the same report and check services.
7. A labelled demo dataset, privacy notice and operator page.

Maps, route checks, accounts, alerts, WhatsApp, SMS, social listening and other cities are outside this release.

## Reports

A report contains an occurrence time, carrier, service state, approximate location, area, source channel and rotating reporter hash. Users can choose their current location or enter an area. They can report an observation from the past 24 hours.

The form should take about 20 seconds. It must reject unknown carriers, invalid issue types, future dates and locations outside the Lagos bounds. It must limit repeat reports and avoid storing names, phone numbers, raw IP addresses or raw user agent strings.

## Area checks

The user selects a Lagos area or location and a carrier. The result shows:

1. Risk level or an unknown result when there is not enough evidence.
2. Structural, temporary or official outage classification.
3. Supporting report count and latest report time.
4. Confidence and relevant incident details.
5. Tower context when tower records are available.

Fewer than three reports always means unknown. The absence of reports is not evidence of good service. Tower presence or absence is context, not proof.

## Scoring

Each report inside the 30 day window receives this time weight. The risk score is the weighted share of reports that describe a problem:

```text
weight = 2 ** (-age_hours / 24)
score = 100 * problem_report_weight / all_report_weight
```

Problem reports across three or more separate ISO weeks are structural. A recent group is temporary. When all reports say service was working, the result says so. A matching active NCC incident is shown as an official outage. Confidence uses the report count and the spread of report dates. The rules and thresholds are covered by unit tests.

## External data

The NCC status page is checked hourly. Failures must leave the last saved incident data available.

OpenCellID is optional. Automated queries remain off until the operator confirms permitted access. The app must handle quota and source errors without affecting reports or checks. A bulk export is the preferred path for larger imports.

The local gazetteer handles common area names. Nominatim is a rate limited fallback. The app caches geocoding results and does not geocode reports in bulk.

## Reliability and operations

1. Scoring runs every 15 minutes.
2. NCC ingestion runs hourly.
3. Tower ingestion runs weekly when access is approved.
4. Retention runs daily and removes raw reports older than 90 days.
5. Each job records its status, count and error.
6. The operator page shows report counts and the latest job status.
7. Jobs can be run again without duplicating records.

The app must work when optional service keys are blank. The scheduler and database need persistent hosting for public use.

## Privacy

Store coordinates rounded to three decimal places. Use a rotating HMAC hash only for rate limits and duplicate checks. Do not publish individual reports, hashes or exact coordinates. The privacy notice must describe storage, purpose, retention, external services and a contact route.

Before public launch, the operator should review the lawful basis and controller duties under the Nigeria Data Protection Act 2023 with an adviser.

## Demo data

Demo data must be labelled on every page and result. It must never be presented as live coverage. When a real report exists, checks use real reports only. Repeated startup must not duplicate seed records.

## Acceptance

1. A new user can submit a report without an account.
2. A check with zero, one or two reports returns an unknown result.
3. Three reports across separate weeks produce a structural result.
4. A recent cluster or matching active incident produces a temporary classification.
5. Invalid time, carrier, issue and location values are rejected.
6. NCC and tower ingestion use fixtures in tests and keep old data after a failure.
7. The app starts without external keys.
8. Tests and compile checks pass.

## Assumptions

1. Areas use a centre and radius, not exact neighbourhood boundaries.
2. The configured bounds cover Lagos metropolis and omit Badagry and Epe.
3. The result radius is 2.5 kilometres.
4. T2 is the current name for 9mobile. The old name remains an accepted alias.
5. NCC reports major incidents only.
6. Tower records are incomplete and do not measure customer experience.

See [architecture](architecture.md) for the data model, jobs and failure handling.
