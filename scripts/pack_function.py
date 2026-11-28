"""Zip function_app/ for `az functionapp deployment source config-zip --build-remote true`.

Python packages are not included: Azure installs requirements.txt during the remote build.
The Linux FFmpeg binaries in function_app/bin/ are included (get them with get_ffmpeg_linux.py).

Usage (PowerShell, from the project folder):
  python -I scripts/pack_function.py function_app out/deploy/function_app.zip
"""
import sys
import zipfile
from pathlib import Path

SKIP_DIRS = {"__pycache__", ".venv"}
SKIP_FILES = {"local.settings.json"}


def main(src, dst):
    src, dst = Path(src), Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    if not (src / "bin" / "ffprobe").exists():
        sys.exit("function_app/bin/ffprobe missing: run scripts/get_ffmpeg_linux.py first")
    count = 0
    with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for path in sorted(src.rglob("*")):
            rel = path.relative_to(src)
            if path.is_dir() or set(rel.parts) & SKIP_DIRS or path.name in SKIP_FILES or path.suffix == ".pyc":
                continue
            z.write(path, rel.as_posix())
            count += 1
            print(" ", rel.as_posix())
    print(f"{count} files, {dst.stat().st_size / 1e6:.1f} MB -> {dst}")


if __name__ == "__main__":
    main(*sys.argv[1:3])
