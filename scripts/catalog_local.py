"""Run the catalog core on the test data locally and score it against manifest.csv.

Usage (PowerShell, from the project folder):
  python -I scripts/catalog_local.py --testdata testdata --out out/local_run [--ffmpeg-bin "<folder with ffmpeg.exe>"]

Writes:
  out/local_run/catalog.jsonl        one catalog record per file (what Cosmos DB will hold)
  out/local_run/previews/...         the previews (what previews/ will hold)
  out/local_run/previews_sheet.png   all previews on one image, for the slides
  out/local_run/report.md            status and field accuracy, timings, reprocessing check
"""
import argparse
import csv
import json
import shutil
import statistics
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "function_app"))
import catalog_core as cc  # noqa: E402

from PIL import Image  # noqa: E402

FIELDS = (("width", "width", 0), ("height", "height", 0), ("fps", "fps", 0.01),
          ("duration_s", "durationS", 0.1), ("codec", "videoCodec", None), ("format", "format", None))


def same(expected, got, tol):
    if expected in ("", None):
        return None
    if tol is None:
        return str(expected).lower() == str(got).lower()
    try:
        return abs(float(expected) - float(got)) <= tol
    except (TypeError, ValueError):
        return False


def contact_sheet(paths, dst, cols=9, tile=200, pad=8):
    rows = (len(paths) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * (tile + pad) + pad, rows * (tile + pad) + pad), (246, 248, 251))
    for i, p in enumerate(paths):
        with Image.open(p) as im:
            im = im.convert("RGB")
            im.thumbnail((tile, tile))
            x = pad + (i % cols) * (tile + pad) + (tile - im.width) // 2
            y = pad + (i // cols) * (tile + pad) + (tile - im.height) // 2
            sheet.paste(im, (x, y))
    sheet.save(dst, optimize=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--testdata", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--ffmpeg-bin", default=None)
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    td, out = Path(a.testdata).resolve(), Path(a.out).resolve()
    ffprobe = str(Path(a.ffmpeg_bin) / "ffprobe.exe") if a.ffmpeg_bin else (shutil.which("ffprobe") or "ffprobe")
    ffmpeg = str(Path(a.ffmpeg_bin) / "ffmpeg.exe") if a.ffmpeg_bin else (shutil.which("ffmpeg") or "ffmpeg")
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)

    films = cc.load_films(td / "raw/catalog/filme.csv")
    manifest = {r["path"]: r for r in csv.DictReader(open(td / "manifest.csv", encoding="utf-8-sig"))}
    files = sorted(p for zone in ("raw", "edge") for p in (td / zone).rglob("*")
                   if p.is_file() and "catalog" not in p.relative_to(td).parts)

    catalog = {}
    for f in files:
        blob = f.relative_to(td).as_posix()
        rec = cc.build_record(blob, f, films, ffprobe, ffmpeg, preview_root=out)
        catalog[rec["id"]] = rec
        print(f"  {rec['status']:7} {rec['processingMs']:6} ms  {blob}")

    # reprocessing: same path again must hit the same record, not add one
    before = len(catalog)
    again = [f for f in files if f.relative_to(td).as_posix() in
             ("raw/clipuri/sintel__trailer_480p.mp4", "raw/afise/own__iphone_photo_01.jpeg", "edge/clipuri/broken__empty.mp4")]
    reprocess_ok = True
    for f in again:
        blob = f.relative_to(td).as_posix()
        rec = cc.build_record(blob, f, films, ffprobe, ffmpeg, preview_root=out)
        old = catalog[rec["id"]]
        strip = lambda r: {k: v for k, v in r.items() if k not in ("processedAt", "processingMs")}  # noqa: E731
        reprocess_ok &= strip(old) == strip(rec)
        catalog[rec["id"]] = rec
    after = len(catalog)

    with open(out / "catalog.jsonl", "w", encoding="utf-8") as fh:
        for rec in catalog.values():
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")

    # ---- scoring against manifest.csv ----
    status_hits, status_total, mismatches = 0, 0, []
    field_hits = defaultdict(lambda: [0, 0])      # group -> [hits, checks]
    for rec in catalog.values():
        m = manifest.get(rec["path"])
        if not m:
            continue
        expected = {"decide": "ok", "skip": "skipped"}.get(m["expected_status"], m["expected_status"])
        status_total += 1
        if rec["status"] == expected:
            status_hits += 1
        else:
            mismatches.append(f"| {rec['path']} | status | {expected} | {rec['status']} {rec['error'] or ''} |")
        if rec["status"] != "ok" or not rec["technical"]:
            continue
        group = "synthetic (ground truth)" if m["truth_source"] == "generation parameters" else "real files (reference)"
        for mkey, rkey, tol in FIELDS:
            if rec["mediaType"] == "video" and mkey == "format":
                continue
            got = rec["technical"].get(rkey)
            want = m.get(mkey)
            if mkey == "format" and want == "MPO":   # decision: iPhone MPO is catalogued as JPEG
                want = "JPEG"
            ok = same(want, got, tol)
            if ok is None:
                continue
            field_hits[group][1] += 1
            field_hits[group][0] += ok
            if not ok:
                mismatches.append(f"| {rec['path']} | {mkey} | {m.get(mkey)} | {got} |")

    dup = defaultdict(list)
    for rec in catalog.values():
        dup[rec["contentHash"]].append(rec["path"])
    duplicates = [paths for paths in dup.values() if len(paths) > 1]

    times = defaultdict(list)
    for rec in catalog.values():
        times[rec["mediaType"]].append(rec["processingMs"])
    previews = sorted(out / rec["preview"] for rec in catalog.values() if rec["preview"])
    contact_sheet(previews, out / "previews_sheet.png")

    counts = defaultdict(int)
    for rec in catalog.values():
        counts[rec["status"]] += 1
    summary = {
        "files": len(catalog),
        "status": dict(counts),
        "statusAgreement": f"{status_hits}/{status_total}",
        "fieldAccuracy": {g: f"{h}/{n}" for g, (h, n) in field_hits.items()},
        "previews": len(previews),
        "reprocessing": {"recordsBefore": before, "recordsAfter": after, "identical": reprocess_ok},
        "duplicateGroups": duplicates,
        "processingMs": {t: {"median": round(statistics.median(v)), "max": max(v), "n": len(v)} for t, v in times.items()},
    }
    lines = ["# Local catalog run", "", "```json", json.dumps(summary, indent=2, ensure_ascii=False), "```", "",
             "## Mismatches", "", "| file | field | expected | got |", "|---|---|---|---|", *(mismatches or ["| none | | | |"])]
    (out / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    if mismatches:
        print("\n".join(["", "MISMATCHES:", *mismatches]))


if __name__ == "__main__":
    main()
