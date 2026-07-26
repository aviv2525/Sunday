"""Tests for services/sunday_data_loader.py -- the Sunday/ dataset loader.
boto3 is monkeypatched throughout so these tests never make a real network
call. This module is deliberately separate from services/s3_data_loader.py
(the existing "raw/"-prefix loader feeding the Bedrock tool) -- these tests
never touch that module.
"""
import json
import time
from datetime import datetime, timedelta, timezone

import pytest

from services import sunday_data_loader as svc


class _FakeS3Client:
    def __init__(self, s3_last_modified):
        self.s3_last_modified = s3_last_modified
        self.head_object_calls = []
        self.download_file_calls = []

    def head_object(self, Bucket, Key):
        self.head_object_calls.append((Bucket, Key))
        return {"LastModified": self.s3_last_modified}

    def download_file(self, Bucket, Key, Filename):
        self.download_file_calls.append((Bucket, Key, Filename))
        with open(Filename, "w", encoding="utf-8") as f:
            f.write("downloaded content")


@pytest.fixture(autouse=True)
def reset_client_cache(monkeypatch):
    monkeypatch.setattr(svc, "_s3_client", None)
    yield
    monkeypatch.setattr(svc, "_s3_client", None)


def test_ensure_file_exists_locally_downloads_when_missing(tmp_path, monkeypatch):
    fake_client = _FakeS3Client(datetime.now(timezone.utc))
    monkeypatch.setattr(svc, "_client", lambda: fake_client)

    result = svc.ensure_file_exists_locally("employees.csv", tmp_path)

    assert result == tmp_path / "employees.csv"
    assert result.exists()
    assert fake_client.download_file_calls == [(svc.S3_BUCKET_NAME, "Sunday/employees.csv", str(result))]


def test_ensure_file_exists_locally_uses_custom_prefix(tmp_path, monkeypatch):
    fake_client = _FakeS3Client(datetime.now(timezone.utc))
    monkeypatch.setattr(svc, "_client", lambda: fake_client)

    svc.ensure_file_exists_locally("employees.csv", tmp_path, prefix="OtherPrefix/")

    assert fake_client.download_file_calls[0][1] == "OtherPrefix/employees.csv"


def test_ensure_file_exists_locally_skips_download_when_local_is_fresh(tmp_path, monkeypatch):
    local_path = tmp_path / "employees.csv"
    local_path.write_text("already here", encoding="utf-8")

    # S3's LastModified is far in the past -- local file (just written) is newer.
    fake_client = _FakeS3Client(datetime(2020, 1, 1, tzinfo=timezone.utc))
    monkeypatch.setattr(svc, "_client", lambda: fake_client)

    svc.ensure_file_exists_locally("employees.csv", tmp_path)

    assert fake_client.download_file_calls == []
    assert local_path.read_text(encoding="utf-8") == "already here"


def test_ensure_file_exists_locally_redownloads_when_s3_is_newer(tmp_path, monkeypatch):
    local_path = tmp_path / "employees.csv"
    local_path.write_text("stale content", encoding="utf-8")

    fake_client = _FakeS3Client(datetime.now(timezone.utc) + timedelta(days=1))
    monkeypatch.setattr(svc, "_client", lambda: fake_client)

    svc.ensure_file_exists_locally("employees.csv", tmp_path)

    assert len(fake_client.download_file_calls) == 1
    assert local_path.read_text(encoding="utf-8") == "downloaded content"


def test_ensure_files_exist_locally_handles_multiple_files(tmp_path, monkeypatch):
    fake_client = _FakeS3Client(datetime.now(timezone.utc))
    monkeypatch.setattr(svc, "_client", lambda: fake_client)

    results = svc.ensure_files_exist_locally(["employees.csv", "branches.csv"], tmp_path)

    assert len(results) == 2
    assert {r.name for r in results} == {"employees.csv", "branches.csv"}


def test_load_all_frames_reads_present_csv_and_json_files(tmp_path):
    (tmp_path / "employees.csv").write_text("employee_id,full_name\n1,Test Employee\n", encoding="utf-8")
    (tmp_path / "owner_scoring_config.json").write_text(json.dumps({"a": 1}), encoding="utf-8")

    frames = svc.load_all_frames(tmp_path)

    assert "employees" in frames
    assert list(frames["employees"]["full_name"]) == ["Test Employee"]
    assert frames["owner_scoring_config"] == {"a": 1}


def test_load_all_frames_skips_absent_files(tmp_path):
    (tmp_path / "employees.csv").write_text("employee_id,full_name\n1,Test Employee\n", encoding="utf-8")
    frames = svc.load_all_frames(tmp_path)
    assert "branches" not in frames


def test_load_all_frames_reads_hebrew_utf8_bom_content(tmp_path):
    content = "question_id,question_he\nQ01,שאלה בעברית\n"
    (tmp_path / "questionnaire_catalog_bilingual.csv").write_bytes(content.encode("utf-8-sig"))

    frames = svc.load_all_frames(tmp_path)

    assert frames["questionnaire_catalog_bilingual"]["question_he"].iloc[0] == "שאלה בעברית"


def test_dataset_version_is_none_when_nothing_present(tmp_path):
    assert svc.dataset_version(tmp_path) is None


def test_dataset_version_changes_when_file_content_changes(tmp_path):
    path = tmp_path / "employees.csv"
    path.write_text("employee_id,full_name\n1,A\n", encoding="utf-8")
    version_1 = svc.dataset_version(tmp_path)

    time.sleep(0.01)
    path.write_text("employee_id,full_name\n1,B\n", encoding="utf-8")
    version_2 = svc.dataset_version(tmp_path)

    assert version_1 is not None
    assert version_1 != version_2


def test_dataset_version_stable_for_unchanged_content(tmp_path):
    path = tmp_path / "employees.csv"
    path.write_text("employee_id,full_name\n1,A\n", encoding="utf-8")
    assert svc.dataset_version(tmp_path) == svc.dataset_version(tmp_path)
