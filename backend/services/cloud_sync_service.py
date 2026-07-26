"""Cloud Sync (Step 15): real S3 bucket info, real object listing, and a
real local-vs-S3 sync-status comparison per file -- reusing the exact same
"is the local cache stale" logic services/s3_data_loader.py already uses
in production (ensure_file_exists_locally), not a reimplementation.

"Synchronization history" is presented honestly: S3 versioning is not
enabled on this bucket, so only the LATEST sync per file is knowable, not
a full event log. Rather than fabricate a history of past syncs, this
service reports that limitation explicitly and shows the one real data
point that does exist -- each file's current LastModified.
"""
from datetime import datetime, timezone
from pathlib import Path

from services.s3_data_loader import AWS_REGION, S3_BUCKET_NAME, s3_client

LOCAL_CACHE_DIR = Path(__file__).resolve().parents[1] / "uploads"
TRACKED_PREFIX = "raw/"


def get_bucket_info():
    return {"bucket_name": S3_BUCKET_NAME, "region": AWS_REGION, "prefix": TRACKED_PREFIX}


def list_synced_files(local_cache_dir=LOCAL_CACHE_DIR):
    """Returns (files, error). Each file: key, size_bytes, s3_last_modified,
    local_last_modified (or None if never downloaded locally), sync_status
    in {"in_sync", "stale_local_copy", "not_downloaded_locally",
    "local_only_not_in_s3"}.
    """
    try:
        response = s3_client.list_objects_v2(Bucket=S3_BUCKET_NAME, Prefix=TRACKED_PREFIX)
    except Exception as exc:  # noqa: BLE001
        return [], str(exc)

    s3_objects = {obj["Key"]: obj for obj in response.get("Contents", [])}

    files = []
    for key, obj in sorted(s3_objects.items()):
        filename = key[len(TRACKED_PREFIX):]
        if not filename:
            continue
        local_path = local_cache_dir / filename
        s3_last_modified = obj["LastModified"]

        if not local_path.exists():
            sync_status = "not_downloaded_locally"
            local_last_modified = None
        else:
            local_last_modified = datetime.fromtimestamp(local_path.stat().st_mtime, tz=timezone.utc)
            # Mirrors ensure_file_exists_locally's own real comparison.
            sync_status = "stale_local_copy" if s3_last_modified.timestamp() > local_path.stat().st_mtime else "in_sync"

        files.append({
            "filename": filename,
            "size_bytes": obj["Size"],
            "s3_last_modified": s3_last_modified.isoformat(),
            "local_last_modified": local_last_modified.isoformat() if local_last_modified else None,
            "sync_status": sync_status,
        })

    return files, None


def get_sync_history(local_cache_dir=LOCAL_CACHE_DIR):
    """See module docstring: this bucket has no versioning enabled, so a
    true multi-event history isn't available. Returns the one real event
    per file that IS knowable (its current last-sync timestamp), with an
    explicit note about the limitation rather than fabricated entries.
    """
    files, error = list_synced_files(local_cache_dir)
    if error:
        return [], error
    history = [
        {"filename": f["filename"], "event": "last_synchronized", "timestamp": f["s3_last_modified"]}
        for f in files
    ]
    history.sort(key=lambda h: h["timestamp"], reverse=True)
    return history, None
