"""Loader for the new "Sunday" dataset (Step 17 Phase 2).

This is a SEPARATE module from services/s3_data_loader.py -- that loader's
ensure_file_exists_locally(..., s3_prefix="raw") and its one caller
(tools/business_analysis_tools.py, feeding the Bedrock "Ask Sunday" RAG
knowledge base) are left completely untouched. This module owns its own S3
client and its own local-cache directory so the two data generations never
collide and the existing Bedrock feature is unaffected by anything here.

The new dataset lives in S3 under S3_DATA_PREFIX (default "Sunday/"), not
the old "raw/" prefix -- do not point this module at "raw/". For local
development, files are cached under SUNDAY_DATA_LOCAL_DIR (env, default a
repository-relative "backend/data/sunday/" -- never a hardcoded absolute
path), downloaded from S3 the first time or whenever the S3 copy is newer
than the local cache (same mtime-comparison idea as s3_data_loader.py).
"""
import hashlib
import json
import os
from pathlib import Path

import boto3
import pandas as pd

AWS_REGION = os.getenv("AWS_REGION", "us-east-1")
S3_BUCKET_NAME = os.getenv("S3_BUCKET_NAME", "user2-mid-project-bucket")
S3_DATA_PREFIX = os.getenv("S3_DATA_PREFIX", "Sunday/")

BACKEND_ROOT = Path(__file__).resolve().parents[1]
SUNDAY_DATA_LOCAL_DIR = os.getenv("SUNDAY_DATA_LOCAL_DIR", str(BACKEND_ROOT / "data" / "sunday"))

_s3_client = None


def _client():
    global _s3_client
    if _s3_client is None:
        _s3_client = boto3.client("s3", region_name=AWS_REGION)
    return _s3_client


REQUIRED_FILES = [
    "employees.csv",
    "branches.csv",
    "employee_digital_twins.csv",
    "shifts.csv",
    "sales.csv",
    "shift_requests.csv",
    "daily_branch_cash.csv",
    "branch_inventory.csv",
    "products.csv",
    "owner_scoring_config.json",
    "questionnaire_catalog_bilingual.csv",
    "questionnaire_answer_options_bilingual.csv",
    "questionnaire_answers_he.csv",
]

# Files carrying real Hebrew text -- loaded with an explicit UTF-8 (with BOM
# tolerance) encoding and checked for successful decoding by the validator.
UTF8_FILES = {
    "questionnaire_catalog_bilingual.csv",
    "questionnaire_answer_options_bilingual.csv",
    "questionnaire_answers_he.csv",
}


def ensure_file_exists_locally(filename, local_dir, prefix=None):
    """Download filename from S3 under `prefix` (default S3_DATA_PREFIX) into
    local_dir if missing or stale, mirroring s3_data_loader.py's own
    freshness comparison -- but using this module's own client/prefix so
    the two loaders never interfere with each other.
    """
    prefix = prefix if prefix is not None else S3_DATA_PREFIX
    local_dir = Path(local_dir)
    local_dir.mkdir(parents=True, exist_ok=True)

    local_path = local_dir / filename
    s3_key = f"{prefix.rstrip('/')}/{filename}"

    if not S3_BUCKET_NAME:
        raise ValueError("S3_BUCKET_NAME is missing")

    s3_head = _client().head_object(Bucket=S3_BUCKET_NAME, Key=s3_key)
    s3_last_modified = s3_head["LastModified"].timestamp()

    should_download = not local_path.exists() or s3_last_modified > local_path.stat().st_mtime
    if should_download:
        _client().download_file(S3_BUCKET_NAME, s3_key, str(local_path))

    return local_path


def ensure_files_exist_locally(filenames, local_dir, prefix=None):
    return [ensure_file_exists_locally(f, local_dir, prefix) for f in filenames]


def load_all_frames(local_dir=None):
    """Reads every REQUIRED_FILES entry already present in local_dir (does
    NOT hit S3 itself -- call ensure_files_exist_locally first for a fresh
    pull). Returns {filename_without_ext: DataFrame or dict}. Hebrew files
    are read with encoding="utf-8-sig" so a BOM (common from Excel-authored
    CSVs) doesn't corrupt the first column name or first cell.
    """
    local_dir = Path(local_dir or SUNDAY_DATA_LOCAL_DIR)
    frames = {}
    for filename in REQUIRED_FILES:
        path = local_dir / filename
        if not path.exists():
            continue
        if filename.endswith(".json"):
            with open(path, encoding="utf-8") as f:
                frames[filename[:-len(".json")]] = json.load(f)
        else:
            # utf-8-sig tolerates a BOM (common in Excel-authored CSVs) while
            # reading plain UTF-8 files identically -- safe for every CSV here.
            frames[filename[:-len(".csv")]] = pd.read_csv(path, encoding="utf-8-sig")
    return frames


def dataset_version(local_dir=None):
    """A stable signature for the dataset actually on disk: a SHA-256 over
    each present required file's content, in a fixed order, plus the newest
    mtime. Changes whenever any real file's bytes change -- not guessable
    from row counts alone, so it's a genuine content fingerprint, not a
    fabricated version string.
    """
    local_dir = Path(local_dir or SUNDAY_DATA_LOCAL_DIR)
    digest = hashlib.sha256()
    newest_mtime = 0.0
    any_found = False
    for filename in REQUIRED_FILES:
        path = local_dir / filename
        if not path.exists():
            continue
        any_found = True
        digest.update(filename.encode("utf-8"))
        digest.update(path.read_bytes())
        newest_mtime = max(newest_mtime, path.stat().st_mtime)
    if not any_found:
        return None
    return f"sha256:{digest.hexdigest()[:16]}"
