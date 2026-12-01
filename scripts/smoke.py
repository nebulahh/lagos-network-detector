"""Read-only smoke test for a running NetWatch Lagos instance.

Usage:
    python -m scripts.smoke http://127.0.0.1:8000
"""
from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request


def _get(base: str, path: str) -> dict:
    request = urllib.request.Request(
        base.rstrip("/") + path,
        headers={"Accept": "application/json", "User-Agent": "NetWatchSmoke/1.0"},
    )
    with urllib.request.urlopen(request, timeout=10) as response:
        return json.loads(response.read().decode("utf-8"))


def main(base: str) -> int:
    checks: list[tuple[str, bool, str]] = []
    try:
        health = _get(base, "/health")
        checks.append(("health", health.get("status") == "ok", str(health)))
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL health: {exc}")
        return 1

    try:
        meta = _get(base, "/api/v1/meta")
        checks.append(("meta carriers", len(meta.get("carriers", [])) == 4, str(meta.get("carriers", [])[:2])))
    except Exception as exc:  # noqa: BLE001
        checks.append(("meta", False, str(exc)))

    try:
        result = _get(base, "/api/v1/check?area_name=Ikeja&carrier=MTN")
        ok = "risk_level" in result and "not_enough_data" in result
        checks.append(("check", ok, f"{result.get('risk_level')} / {result.get('report_count')} reports"))
    except Exception as exc:  # noqa: BLE001
        checks.append(("check", False, str(exc)))

    failed = False
    for name, ok, detail in checks:
        print(f"{'PASS' if ok else 'FAIL'} {name}: {detail}")
        failed = failed or not ok
    return 1 if failed else 0


if __name__ == "__main__":
    url = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"
    raise SystemExit(main(url))
