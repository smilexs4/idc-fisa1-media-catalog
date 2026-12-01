"""Actual Azure cost per service, read from Azure Cost Management (for the I8 report).

Usage (PowerShell, signed in with az login):
  $env:ARM_TOKEN = az account get-access-token --query accessToken -o tsv
  $env:SUBSCRIPTION_ID = az account show --query id -o tsv
  python -I scripts/cost_report.py 2026-11-20 2026-12-31 --rg rg-idc-check --files 41

Cost data lags 8-24 h. The Cost Management API allows only a few queries per minute;
on HTTP 429 the script waits as long as the service asks and tries again.
"""
import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request

API = "https://management.azure.com/subscriptions/{sub}/providers/Microsoft.CostManagement/query?api-version=2023-11-01"


def query(sub, token, body, attempts=6):
    req = urllib.request.Request(
        API.format(sub=sub),
        data=json.dumps(body).encode(),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        method="POST",
    )
    for attempt in range(attempts):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.load(r)["properties"]
        except urllib.error.HTTPError as e:
            if e.code != 429 or attempt == attempts - 1:
                raise
            wait = 30
            for h in ("x-ms-ratelimit-microsoft.costmanagement-qpu-retry-after", "Retry-After"):
                if e.headers.get(h, "").isdigit():
                    wait = int(e.headers[h])
                    break
            print(f"throttled (429), waiting {wait} s", file=sys.stderr)
            time.sleep(wait)


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser()
    p.add_argument("start", help="first day, YYYY-MM-DD")
    p.add_argument("end", help="last day, YYYY-MM-DD")
    p.add_argument("--rg", help="only this resource group")
    p.add_argument("--files", type=int, help="number of catalogued files, for the cost per file")
    a = p.parse_args()

    sub, token = os.environ.get("SUBSCRIPTION_ID"), os.environ.get("ARM_TOKEN")
    if not sub or not token:
        sys.exit("set SUBSCRIPTION_ID and ARM_TOKEN (see the docstring)")

    dataset = {
        "granularity": "None",
        "aggregation": {"totalCost": {"name": "Cost", "function": "Sum"}},
        "grouping": [
            {"type": "Dimension", "name": "ServiceName"},
            {"type": "Dimension", "name": "MeterSubCategory"},
        ],
    }
    if a.rg:
        dataset["filter"] = {"dimensions": {"name": "ResourceGroupName", "operator": "In", "values": [a.rg]}}
    body = {
        "type": "ActualCost",
        "timeframe": "Custom",
        "timePeriod": {"from": f"{a.start}T00:00:00Z", "to": f"{a.end}T23:59:59Z"},
        "dataset": dataset,
    }
    res = query(sub, token, body)
    cols = [c["name"] for c in res["columns"]]
    rows = [dict(zip(cols, r)) for r in res["rows"]]
    rows.sort(key=lambda r: (-r["Cost"], r["ServiceName"]))
    cur = rows[0]["Currency"] if rows else "EUR"

    print(f"Actual cost {a.start} .. {a.end}" + (f", resource group {a.rg}" if a.rg else ", whole subscription"))
    print(f"| Service | Meter | Cost ({cur}) |\n|---|---|---:|")
    for r in rows:
        print(f"| {r['ServiceName']} | {r['MeterSubCategory']} | {r['Cost']:.6f} |")
    total = sum(r["Cost"] for r in rows)
    print(f"| **Total** | | **{total:.6f}** |")
    if a.files:
        print(f"\nper file: {total / a.files:.7f} {cur} ({a.files} files)")


if __name__ == "__main__":
    main()
