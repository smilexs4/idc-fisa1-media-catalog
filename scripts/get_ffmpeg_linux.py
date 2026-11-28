"""Download the static Linux FFmpeg build and put ffmpeg + ffprobe into function_app/bin/.

The Function runs on Linux (Flex Consumption), so it needs Linux binaries, not the Windows
FFmpeg used locally. Source: https://johnvansickle.com/ffmpeg/ (GPLv3 static builds).
The archive is checked against the MD5 the site publishes before anything is extracted.

Usage (PowerShell, from the project folder):
  python -I scripts/get_ffmpeg_linux.py function_app/bin
"""
import hashlib
import posixpath
import sys
import tarfile
import tempfile
import urllib.request
from pathlib import Path

URL = "https://johnvansickle.com/ffmpeg/releases/ffmpeg-release-amd64-static.tar.xz"


def main(target):
    target = Path(target)
    target.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as work:
        archive = Path(work) / "ffmpeg.tar.xz"
        print("downloading", URL)
        urllib.request.urlretrieve(URL, archive)
        published = urllib.request.urlopen(URL + ".md5", timeout=30).read().decode().split()[0]
        local = hashlib.md5(archive.read_bytes()).hexdigest()
        if published != local:
            sys.exit(f"MD5 mismatch: published {published}, downloaded {local}")
        print("MD5 ok:", local)
        wanted = {"ffmpeg", "ffprobe"}
        with tarfile.open(archive, "r:xz") as tar:
            for member in tar.getmembers():
                name = posixpath.basename(member.name)
                if member.isfile() and name in wanted and member.name.count("/") == 1 and ".." not in member.name:
                    with tar.extractfile(member) as src, open(target / name, "wb") as dst:  # fixed names, no archive paths
                        dst.write(src.read())
                    print("extracted", member.name)
                    wanted.discard(name)
        if wanted:
            sys.exit(f"not found in the archive: {sorted(wanted)}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "function_app/bin")
