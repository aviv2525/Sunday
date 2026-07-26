"""API tests for the Step 15 platform/infrastructure/cloud-sync/automation
routes, against isolated Test*-prefixed tables (see tests/conftest.py).
"""
import app as app_module
from services import cloud_sync_service, infrastructure_status_service, platform_overview_service


def _patch_s3(monkeypatch, contents=None):
    fake = lambda **kwargs: {"Contents": contents or []}
    monkeypatch.setattr(platform_overview_service.s3_client, "list_objects_v2", fake)


def test_platform_overview_route(monkeypatch):
    _patch_s3(monkeypatch)
    app_module.app.testing = True
    client = app_module.app.test_client()

    res = client.get("/platform/overview")
    assert res.status_code == 200
    data = res.get_json()
    assert "kpis" in data
    assert "recent_activity" in data
    assert "system_status" in data


def test_infrastructure_status_route(monkeypatch):
    _patch_s3(monkeypatch)
    app_module.app.testing = True
    client = app_module.app.test_client()

    res = client.get("/platform/infrastructure-status")
    assert res.status_code == 200
    services = res.get_json()["services"]
    assert {s["service"] for s in services} == {
        "Cloud", "Automation", "AI Assistant (Ollama)", "ML", "Simulation Engine", "Planning Engine",
    }


def test_cloud_sync_bucket_info_route():
    app_module.app.testing = True
    client = app_module.app.test_client()
    res = client.get("/cloud-sync/bucket-info")
    assert res.status_code == 200
    assert res.get_json()["bucket_name"] == cloud_sync_service.S3_BUCKET_NAME


def test_cloud_sync_files_route(monkeypatch):
    monkeypatch.setattr(cloud_sync_service.s3_client, "list_objects_v2", lambda **kwargs: {"Contents": []})
    app_module.app.testing = True
    client = app_module.app.test_client()
    res = client.get("/cloud-sync/files")
    assert res.status_code == 200
    assert res.get_json()["files"] == []


def test_cloud_sync_history_route(monkeypatch):
    monkeypatch.setattr(cloud_sync_service.s3_client, "list_objects_v2", lambda **kwargs: {"Contents": []})
    app_module.app.testing = True
    client = app_module.app.test_client()
    res = client.get("/cloud-sync/history")
    assert res.status_code == 200
    data = res.get_json()
    assert data["history"] == []
    assert "versioning" in data["note"]


def test_automation_status_route_is_honest():
    app_module.app.testing = True
    client = app_module.app.test_client()
    res = client.get("/automation/status")
    assert res.status_code == 200
    data = res.get_json()
    assert data["status"] == "not_connected"
    assert data["workflows"] == []


def test_automation_webhook_route_acknowledges_without_acting():
    app_module.app.testing = True
    client = app_module.app.test_client()
    res = client.post("/automation/webhook", json={"event": "test"})
    assert res.status_code == 200
    data = res.get_json()
    assert data["status"] == "received"
    assert data["processed"] is False
