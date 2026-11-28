# Test data · Fisa 1 (media ingestion & cataloguing)

Built by `scripts/build_testdata.py` from the files in `res/`. Rebuild with `--clean`.

- `raw/` is the normal set: upload it to the `raw/` zone of the Data Lake.
  - `clipuri/` S1 clips · `afise/` S2 posters and images · `catalog/filme.csv` S3 film catalog
- `edge/` holds edge cases (other containers, duplicates, odd names, broken files), uploaded separately.
- `manifest.csv` lists every file with the expected status (`ok`, `error`, `skip`, `decide`) and reference values.
  Synthetic clips: the values are the generation parameters. Other files: measured locally with ffprobe / Pillow.

Naming rule: `<film_id>__<anything>.<ext>`. The part before `__` is matched against `film_id` in `filme.csv`;
no match means the record has no film metadata (not an error).

## Attribution
- Sintel (2010), Big Buck Bunny (2008): (c) Blender Foundation, CC BY 3.0, durian.blender.org / peach.blender.org
- Elephants Dream (2006): (c) Blender Foundation / Netherlands Media Art Institute, CC BY 2.5, orange.blender.org
- PNG transparency demonstration: Daniel G., Ed g2s, CyberShadow, Wikimedia Commons, CC BY-SA 3.0 or GFDL
- iPhone photos, clips and the screenshot: the team's own. Synthetic clips: generated with FFmpeg.
