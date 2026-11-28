"""Flatten catalog.jsonl into one CSV row per file, for a Power BI prototype.

The columns use the same names Power Query gets when it expands the Cosmos DB
documents (technical.width -> width ...), so the report can later switch its
source from this CSV to Cosmos DB without changing the visuals.

Usage (PowerShell, from the project folder):
  python -I scripts/export_report_csv.py out/local_run/catalog.jsonl out/local_run/catalog_flat.csv
"""
import csv
import json
import sys

# Power BI sorts text alphabetically; these ranks give the classes their natural order ("Sort by column")
RESOLUTION_RANK = {"<640 px": 1, "640–1279 px": 2, "1280–1919 px": 3, "1920–3839 px": 4, "≥3840 px": 5}
DURATION_RANK = {"<10 s": 1, "10–60 s": 2, "1–5 min": 3, ">5 min": 4}

COLUMNS = ["id", "path", "fileName", "extension", "mediaType", "status", "error", "sizeMB",
           "width", "height", "resolutionClass", "resolutionRank", "orientation", "durationS", "durationBucket",
           "durationRank", "fps",
           "variableFrameRate", "videoCodec", "container", "hasAudio", "format", "exifOrientation",
           "filmMatch", "filmId", "filmTitle", "filmYear", "filmGenre", "filmLicense",
           "preview", "processedAt", "processingMs"]


def main(src, dst):
    rows = []
    for line in open(src, encoding="utf-8"):
        rec = json.loads(line)
        tech = rec.get("technical") or {}
        film = rec.get("film") or {}
        row = {k: rec.get(k) for k in COLUMNS if k in rec}
        row.update({k: tech.get(k) for k in COLUMNS if k in tech})
        row.update(sizeMB=round(rec["sizeBytes"] / 1e6, 2), filmTitle=film.get("titlu"), filmYear=film.get("an"),
                   filmGenre=film.get("gen"), filmLicense=film.get("licenta"),
                   resolutionRank=RESOLUTION_RANK.get(tech.get("resolutionClass")),
                   durationRank=DURATION_RANK.get(tech.get("durationBucket")))
        rows.append(row)
    # utf-8-sig: Power BI and Excel then read ă, ș, ț and the – in the class labels correctly
    with open(dst, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS)
        w.writeheader()
        w.writerows(rows)
    print(f"{len(rows)} rows -> {dst}")


if __name__ == "__main__":
    main(*sys.argv[1:3])
