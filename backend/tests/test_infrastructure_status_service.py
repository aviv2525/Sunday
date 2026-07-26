import pytest

from services import infrastructure_status_service as svc


@pytest.fixture
def repos(shift_simulation_repo, weekly_schedule_recommendation_repo):
    return {"simulation_repo": shift_simulation_repo, "schedule_repo": weekly_schedule_recommendation_repo}


def test_cloud_service_reports_operational_when_reachable(repos, monkeypatch):
    monkeypatch.setattr(svc.s3_client, "list_objects_v2", lambda **kwargs: {"Contents": []})
    result = svc.get_infrastructure_status(**repos)
    cloud = next(s for s in result["services"] if s["service"] == "Cloud")
    assert cloud["status"] == "Operational"
    assert cloud["connection_state"] == "Connected"


def test_cloud_service_reports_disconnected_honestly_on_failure(repos, monkeypatch):
    def _raise(**kwargs):
        raise RuntimeError("no network")
    monkeypatch.setattr(svc.s3_client, "list_objects_v2", _raise)

    result = svc.get_infrastructure_status(**repos)
    cloud = next(s for s in result["services"] if s["service"] == "Cloud")
    assert cloud["status"] == "Disconnected"
    assert "no network" in cloud["detail"]


def test_automation_is_honestly_not_connected(repos, monkeypatch):
    monkeypatch.setattr(svc.s3_client, "list_objects_v2", lambda **kwargs: {"Contents": []})
    result = svc.get_infrastructure_status(**repos)
    automation = next(s for s in result["services"] if s["service"] == "Automation")
    assert automation["status"] == "Not Connected"
    assert automation["last_activity"] is None


def test_ai_status_reflects_ollama_unreachable(repos, monkeypatch):
    monkeypatch.setattr(svc.s3_client, "list_objects_v2", lambda **kwargs: {"Contents": []})
    monkeypatch.setattr(
        svc.ollama_client, "check_availability",
        lambda: {"ok": False, "reason": "Could not connect", "mode": "cloud"},
    )

    result = svc.get_infrastructure_status(**repos)
    ai = next(s for s in result["services"] if s["service"] == "AI Assistant (Ollama)")
    assert ai["status"] == "Not Connected"


def test_ai_status_reflects_ollama_reachable(repos, monkeypatch):
    monkeypatch.setattr(svc.s3_client, "list_objects_v2", lambda **kwargs: {"Contents": []})
    monkeypatch.setattr(
        svc.ollama_client, "check_availability",
        lambda: {"ok": True, "mode": "cloud", "model": "gpt-oss:120b-cloud", "version": "0.1.0"},
    )

    result = svc.get_infrastructure_status(**repos)
    ai = next(s for s in result["services"] if s["service"] == "AI Assistant (Ollama)")
    assert ai["status"] == "Operational"


def test_ml_status_not_trained_when_no_artifacts(repos, monkeypatch, tmp_path):
    monkeypatch.setattr(svc.s3_client, "list_objects_v2", lambda **kwargs: {"Contents": []})
    monkeypatch.setattr(svc, "ML_ARTIFACTS_DIR", tmp_path / "does-not-exist")

    result = svc.get_infrastructure_status(**repos)
    ml = next(s for s in result["services"] if s["service"] == "ML")
    assert ml["status"] == "Not Trained"


def test_ml_status_reads_real_metadata_when_trained(repos, monkeypatch, tmp_path):
    import json
    monkeypatch.setattr(svc.s3_client, "list_objects_v2", lambda **kwargs: {"Contents": []})
    version_dir = tmp_path / "v1_test"
    version_dir.mkdir(parents=True)
    (version_dir / "metadata.json").write_text(json.dumps({"training_timestamp": "2026-06-01T00:00:00+00:00"}))
    monkeypatch.setattr(svc, "ML_ARTIFACTS_DIR", tmp_path)

    result = svc.get_infrastructure_status(**repos)
    ml = next(s for s in result["services"] if s["service"] == "ML")
    assert ml["status"] == "Shadow Mode (not live)"
    assert ml["last_activity"] == "2026-06-01T00:00:00+00:00"


def test_planning_and_simulation_engine_reflect_real_counts(repos, monkeypatch):
    monkeypatch.setattr(svc.s3_client, "list_objects_v2", lambda **kwargs: {"Contents": []})
    repos["schedule_repo"].create({"schedule_id": "s1", "scheduling_cycle_id": "c1", "created_at": "2026-01-01T00:00:00+00:00"})
    repos["simulation_repo"].create({"simulation_id": "sim1", "created_at": "2026-01-02T00:00:00+00:00"})

    result = svc.get_infrastructure_status(**repos)
    planning = next(s for s in result["services"] if s["service"] == "Planning Engine")
    simulation = next(s for s in result["services"] if s["service"] == "Simulation Engine")
    assert planning["status"] == "Operational"
    assert "1 schedule(s)" in planning["connection_state"]
    assert simulation["status"] == "Operational"
    assert "1 simulation(s)" in simulation["connection_state"]
