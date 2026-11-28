"""Read the catalog back from Cosmos DB and compare it with the local run.

Uses only the standard library: the Entra ID token comes from the Azure CLI
(az account get-access-token --scope https://cosmos.azure.com/.default), passed in COSMOS_TOKEN.
The signed-in user needs the Cosmos DB data role granted in infra/main.bicep (operatorPrincipalId).

Usage (PowerShell):
  $env:COSMOS_TOKEN = az account get-access-token --scope https://cosmos.azure.com/.default --query accessToken -o tsv
  python -I scripts/cosmos_check.py <cosmos endpoint> out/local_run/catalog.jsonl [out/cloud_run]
"""
import json
import os
import statistics
import sys
import urllib.parse
import urllib.request
from email.utils import formatdate
from pathlib import Path

FIELDS = ("status", "error", "mediaType", "filmMatch", "contentHash")


def cloud_path(local_path: str) -> str:
    """Edge cases are uploaded to raw/edge/..., the normal set to raw/... (same path as locally)."""
    return "raw/" + local_path if local_path.startswith("edge/") else local_path
TECH = ("width", "height", "resolutionClass", "orientation", "durationS", "fps", "videoCodec", "container",
        "format", "variableFrameRate")


def query_all(endpoint: str, token: str, db: str = "catalog", coll: str = "media") -> list:
    url = f"{endpoint.rstrip('/')}/dbs/{db}/colls/{coll}/docs"
    docs, continuation = [], None
    while True:
        headers = {
            "Authorization": urllib.parse.quote(f"type=aad&ver=1.0&sig={token}"),
            "x-ms-date": formatdate(usegmt=True),
            "x-ms-version": "2018-12-31",
            "Content-Type": "application/query+json",
            "x-ms-documentdb-isquery": "True",
            "x-ms-documentdb-query-enablecrosspartition": "True",
            "x-ms-max-item-count": "100",
        }
        if continuation:
            headers["x-ms-continuation"] = continuation
        req = urllib.request.Request(url, data=json.dumps({"query": "SELECT * FROM c", "parameters": []}).encode(),
                                     headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=60) as resp:
            docs += json.loads(resp.read())["Documents"]
            continuation = resp.headers.get("x-ms-continuation")
        if not continuation:
            return docs


def main(endpoint, local_jsonl, out_dir=None):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    docs = query_all(endpoint, os.environ["COSMOS_TOKEN"])
    cloud = {d["path"]: d for d in docs}
    local = {cloud_path(r["path"]): r for r in (json.loads(line) for line in open(local_jsonl, encoding="utf-8"))}
    local = {p: r for p, r in local.items() if p in cloud or not p.startswith("raw/edge/") or any(k.startswith("raw/edge/") for k in cloud)}
    print(f"records in Cosmos DB: {len(cloud)} · local records compared: {len(local)}")

    missing = sorted(p for p in local if p not in cloud)
    same, diffs = 0, []
    status_ok = 0
    for p, loc in local.items():
        c = cloud.get(p)
        if not c:
            continue
        status_ok += loc["status"] == c.get("status")
        for k in FIELDS:
            (diffs.append(f"{loc['path']}: {k} local={loc[k]} cloud={c.get(k)}") if loc[k] != c.get(k) else None)
        lt, ct = loc.get("technical") or {}, c.get("technical") or {}
        for k in TECH:
            if lt.get(k) != ct.get(k):
                diffs.append(f"{loc['path']}: technical.{k} local={lt.get(k)} cloud={ct.get(k)}")
            else:
                same += 1
    ingest = [c["ingest"] for c in cloud.values() if c.get("ingest")]
    lat = [x["latencyMs"] for x in ingest]
    fn = [x["functionMs"] for x in ingest]
    statuses = {}
    for c in cloud.values():
        statuses[c["status"]] = statuses.get(c["status"], 0) + 1
    copies = {}
    for c in cloud.values():
        copies.setdefault(c["contentHash"], []).append(c["path"])
    summary = {
        "records": len(cloud),
        "status": statuses,
        "statusAgreement": f"{status_ok}/{len(local) - len(missing)}",
        "copyGroups": [sorted(v) for v in copies.values() if len(v) > 1],
        "missing": missing,
        "technicalFieldsEqual": f"{same}/{same + sum(1 for d in diffs if '.technical.' in d or ': technical.' in d)}",
        "differences": diffs,
        "latencyMs": {"median": round(statistics.median(lat)), "max": max(lat)} if lat else None,
        "functionMs": {"median": round(statistics.median(fn)), "max": max(fn)} if fn else None,
        "previews": sum(1 for c in cloud.values() if c.get("preview")),
    }
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    if out_dir:
        Path(out_dir).mkdir(parents=True, exist_ok=True)
        with open(Path(out_dir) / "catalog_cloud.jsonl", "w", encoding="utf-8") as fh:
            for d in cloud.values():
                fh.write(json.dumps({k: v for k, v in d.items() if not k.startswith("_")}, ensure_ascii=False) + "\n")
        (Path(out_dir) / "summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main(*sys.argv[1:4])
