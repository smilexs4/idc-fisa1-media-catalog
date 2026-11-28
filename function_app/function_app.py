"""Azure Function (Flex Consumption, Python): catalogue every new file in the raw/ container.

Event Grid (BlobCreated on raw/) -> this function -> catalog_core.build_record()
  -> preview JPEG into the previews/ container
  -> catalog record upserted into Cosmos DB (id = sha1(path), so reprocessing never duplicates)

Security: no keys anywhere. Storage and Cosmos DB are reached with the Function App's
managed identity (DefaultAzureCredential); the roles are granted in infra/main.bicep.

Retries: unreadable media is NOT an exception: it is recorded with status "error".
Infrastructure failures (download, upload, Cosmos) raise, so Event Grid redelivers the event.
"""
import logging
import os
import shutil
import stat
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from urllib.parse import unquote, urlparse

import azure.functions as func
from azure.core.exceptions import ResourceNotFoundError
from azure.cosmos import CosmosClient
from azure.identity import DefaultAzureCredential
from azure.storage.blob import BlobServiceClient, ContentSettings

import catalog_core as cc

app = func.FunctionApp()

RAW_CONTAINER = os.environ.get("RAW_CONTAINER", "raw")
PREVIEW_CONTAINER = os.environ.get("PREVIEW_CONTAINER", "previews")
FILM_CATALOG_BLOB = os.environ.get("FILM_CATALOG_BLOB", "catalog/filme.csv")   # inside raw/

_credential = DefaultAzureCredential()
_blobs = BlobServiceClient(os.environ["STORAGE_BLOB_URL"], credential=_credential)
_catalog = (CosmosClient(os.environ["COSMOS_ENDPOINT"], credential=_credential)
            .get_database_client(os.environ.get("COSMOS_DATABASE", "catalog"))
            .get_container_client(os.environ.get("COSMOS_CONTAINER", "media")))
_films: dict | None = None
_tools: dict | None = None


def ffmpeg_tools() -> dict:
    """Static Linux FFmpeg ships in bin/. The deployed package is read-only and a zip made on
    Windows loses the execute bit, so copy the binaries to /tmp once and make them executable."""
    global _tools
    if _tools is None:
        target = Path(tempfile.gettempdir()) / "ffbin"
        target.mkdir(exist_ok=True)
        _tools = {}
        for name in ("ffprobe", "ffmpeg"):
            dst = target / name
            if not dst.exists():
                shutil.copyfile(Path(__file__).parent / "bin" / name, dst)
            dst.chmod(dst.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
            _tools[name] = str(dst)
    return _tools


def film_catalog() -> dict:
    """filme.csv from raw/catalog/, cached per instance; reloaded when the CSV is re-uploaded."""
    global _films
    if _films is None:
        try:
            text = _blobs.get_blob_client(RAW_CONTAINER, FILM_CATALOG_BLOB).download_blob().readall().decode("utf-8")
        except ResourceNotFoundError:
            logging.warning("film catalog %s/%s not found; records get no film metadata", RAW_CONTAINER, FILM_CATALOG_BLOB)
            return {}
        csv_file = Path(tempfile.gettempdir()) / "filme.csv"
        csv_file.write_text(text, encoding="utf-8")
        _films = cc.load_films(csv_file)
    return _films


@app.event_grid_trigger(arg_name="event")
def catalog_new_file(event: func.EventGridEvent) -> None:
    global _films
    started = time.perf_counter()
    data = event.get_json()
    path = unquote(urlparse(data["url"]).path).lstrip("/")      # raw/clipuri/x.mp4 (blob or dfs endpoint)
    container, _, name = path.partition("/")

    if container != RAW_CONTAINER:
        logging.info("ignored %s: not in %s/", path, RAW_CONTAINER)
        return
    if data.get("api") == "CreateFile":                            # Data Lake: empty create before FlushWithClose
        logging.info("ignored %s: CreateFile event, waiting for the flush", path)
        return
    if name == FILM_CATALOG_BLOB or name.startswith("catalog/"):
        _films = None                                              # new CSV: reload on the next file
        logging.info("film catalog updated: %s", path)
        return

    with tempfile.TemporaryDirectory() as work:
        local = Path(work) / PurePosixPath(name).name               # keep the extension
        with open(local, "wb") as fh:
            _blobs.get_blob_client(container, name).download_blob().readinto(fh)

        tools = ffmpeg_tools()
        preview_root = Path(work) / "out"
        record = cc.build_record(path, local, film_catalog(), tools["ffprobe"], tools["ffmpeg"],
                                 preview_root=preview_root)

        if record["preview"]:
            preview_container, _, preview_name = record["preview"].partition("/")
            with open(preview_root / record["preview"], "rb") as fh:
                _blobs.get_blob_client(preview_container, preview_name).upload_blob(
                    fh, overwrite=True, content_settings=ContentSettings(content_type="image/jpeg"))

    now = datetime.now(timezone.utc)
    event_time = event.event_time or now
    record["ingest"] = {
        "eventId": event.id,
        "eventTime": event_time.isoformat(timespec="milliseconds"),
        "catalogedAt": now.isoformat(timespec="milliseconds"),
        "latencyMs": round((now - event_time).total_seconds() * 1000),   # upload -> record in the catalog
        "functionMs": round((time.perf_counter() - started) * 1000),
    }
    _catalog.upsert_item(record)
    logging.info("catalogued %s: %s in %d ms", path, record["status"], record["ingest"]["functionMs"])
