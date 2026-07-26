from datetime import datetime, timedelta, timezone

from services import cloud_sync_service as svc


def test_bucket_info_reflects_real_config():
    info = svc.get_bucket_info()
    assert info["bucket_name"] == svc.S3_BUCKET_NAME
    assert info["region"] == svc.AWS_REGION
    assert info["prefix"] == "raw/"


def test_list_synced_files_reports_not_downloaded_locally(monkeypatch, tmp_path):
    s3_time = datetime.now(timezone.utc)
    monkeypatch.setattr(svc.s3_client, "list_objects_v2", lambda **kwargs: {
        "Contents": [{"Key": "raw/employees.csv", "Size": 1234, "LastModified": s3_time}],
    })

    files, error = svc.list_synced_files(local_cache_dir=tmp_path / "no_local_cache")
    assert error is None
    assert files[0]["filename"] == "employees.csv"
    assert files[0]["sync_status"] == "not_downloaded_locally"
    assert files[0]["local_last_modified"] is None


def test_list_synced_files_reports_in_sync_when_local_is_newer(monkeypatch, tmp_path):
    local_dir = tmp_path / "uploads"
    local_dir.mkdir()
    local_file = local_dir / "employees.csv"
    local_file.write_text("data")

    s3_time = datetime.now(timezone.utc) - timedelta(days=1)  # older than the local file
    monkeypatch.setattr(svc.s3_client, "list_objects_v2", lambda **kwargs: {
        "Contents": [{"Key": "raw/employees.csv", "Size": 4, "LastModified": s3_time}],
    })

    files, error = svc.list_synced_files(local_cache_dir=local_dir)
    assert files[0]["sync_status"] == "in_sync"


def test_list_synced_files_reports_stale_when_s3_is_newer(monkeypatch, tmp_path):
    local_dir = tmp_path / "uploads"
    local_dir.mkdir()
    (local_dir / "employees.csv").write_text("data")

    s3_time = datetime.now(timezone.utc) + timedelta(days=1)  # newer than the local file
    monkeypatch.setattr(svc.s3_client, "list_objects_v2", lambda **kwargs: {
        "Contents": [{"Key": "raw/employees.csv", "Size": 4, "LastModified": s3_time}],
    })

    files, error = svc.list_synced_files(local_cache_dir=local_dir)
    assert files[0]["sync_status"] == "stale_local_copy"


def test_list_synced_files_returns_error_on_failure(monkeypatch, tmp_path):
    def _raise(**kwargs):
        raise RuntimeError("access denied")
    monkeypatch.setattr(svc.s3_client, "list_objects_v2", _raise)

    files, error = svc.list_synced_files(local_cache_dir=tmp_path)
    assert files == []
    assert "access denied" in error


def test_sync_history_sorted_newest_first(monkeypatch, tmp_path):
    older = datetime(2026, 1, 1, tzinfo=timezone.utc)
    newer = datetime(2026, 6, 1, tzinfo=timezone.utc)
    monkeypatch.setattr(svc.s3_client, "list_objects_v2", lambda **kwargs: {
        "Contents": [
            {"Key": "raw/a.csv", "Size": 1, "LastModified": older},
            {"Key": "raw/b.csv", "Size": 1, "LastModified": newer},
        ],
    })

    history, error = svc.get_sync_history(local_cache_dir=tmp_path)
    assert error is None
    assert history[0]["filename"] == "b.csv"
    assert history[1]["filename"] == "a.csv"
