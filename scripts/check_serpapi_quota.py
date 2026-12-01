#!/usr/bin/env python3
"""Safely report SerpApi account quota without printing secrets or account PII."""
from __future__ import annotations

import json
import os
import sys
from urllib import error, parse, request


def main() -> int:
    api_key = os.environ.get("SERPAPI_API_KEY", "").strip()
    if not api_key:
        print("SERPAPI_QUOTA_STATUS=missing_secret")
        print("Set the SERPAPI_API_KEY GitHub Actions secret to run this check.")
        return 2

    url = "https://serpapi.com/account.json?" + parse.urlencode({"api_key": api_key})
    req = request.Request(
        url,
        headers={"Accept": "application/json", "User-Agent": "HonestTroveQuotaCheck/1.0"},
        method="GET",
    )
    try:
        with request.urlopen(req, timeout=30) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except error.HTTPError as exc:
        # Do not print the exception: request URLs can contain the API key.
        print(f"SERPAPI_QUOTA_STATUS=http_{exc.code}")
        print("SerpApi account endpoint rejected the request; verify the stored key and account.")
        return 1
    except (error.URLError, TimeoutError, json.JSONDecodeError):
        print("SERPAPI_QUOTA_STATUS=request_failed")
        print("Could not read the SerpApi account endpoint.")
        return 1

    if not isinstance(payload, dict) or payload.get("error"):
        print("SERPAPI_QUOTA_STATUS=invalid_response")
        print("SerpApi returned an error or an unexpected response.")
        return 1

    safe_fields = (
        "account_status",
        "plan_name",
        "plan_renewal_date",
        "searches_per_month",
        "plan_searches_left",
        "extra_credits",
        "total_searches_left",
        "this_month_usage",
        "this_hour_searches",
        "account_rate_limit_per_hour",
    )
    summary = {name: payload.get(name) for name in safe_fields if name in payload}
    status = str(payload.get("account_status") or "").strip().lower()
    left = payload.get("total_searches_left", payload.get("plan_searches_left"))
    if isinstance(left, (int, float)) and left <= 0:
        result = "quota_exhausted"
    elif isinstance(left, (int, float)) and left > 0 and (not status or status in {"active", "ok"}):
        result = "quota_available"
    elif status and status not in {"active", "ok"}:
        result = "account_not_active"
    else:
        result = "checked"

    print(f"SERPAPI_QUOTA_STATUS={result}")
    print(json.dumps(summary, indent=2, ensure_ascii=False))

    summary_path = os.environ.get("GITHUB_STEP_SUMMARY", "").strip()
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as handle:
            handle.write("## SerpApi quota check\n\n")
            handle.write(f"**Status:** {result}\n\n")
            handle.write("| Field | Value |\n|---|---:|\n")
            for name, value in summary.items():
                handle.write(f"| {name} | {value} |\n")
    return 0 if result in {"quota_available", "quota_exhausted", "checked"} else 1


if __name__ == "__main__":
    sys.exit(main())
