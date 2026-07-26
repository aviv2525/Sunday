"""Infrastructure Status (Step 15): a real, honest status check for each of
Sunday's 6 subsystems. Every field is either a direct live check or a
plain read of existing data -- there are no fabricated health indicators.
Where a subsystem isn't actually connected yet (Automation/n8n), that is
reported plainly as "Not Connected", not disguised as healthy.
"""
import json
from datetime import datetime, timezone
from pathlib import Path

from repositories.shift_simulation_repository import ShiftSimulationRepository
from repositories.weekly_schedule_recommendation_repository import WeeklyScheduleRecommendationRepository
from services import ollama_client
from services.s3_data_loader import S3_BUCKET_NAME, s3_client

ML_ARTIFACTS_DIR = Path(__file__).resolve().parents[1] / "ml" / "artifacts"


def _cloud_status():
    try:
        response = s3_client.list_objects_v2(Bucket=S3_BUCKET_NAME, Prefix="raw/")
        contents = response.get("Contents", [])
        last_modified = max((obj["LastModified"] for obj in contents), default=None)
        return {
            "service": "Cloud",
            "status": "Operational",
            "connection_state": "Connected",
            "last_activity": last_modified.isoformat() if last_modified else None,
            "detail": f"{len(contents)} object(s) in s3://{S3_BUCKET_NAME}/raw/",
        }
    except Exception as exc:  # noqa: BLE001 -- the check itself IS the failure signal
        return {
            "service": "Cloud", "status": "Disconnected", "connection_state": "Error",
            "last_activity": None, "detail": str(exc),
        }


def _automation_status():
    # No n8n integration exists yet -- reported honestly, not simulated.
    return {
        "service": "Automation", "status": "Not Connected", "connection_state": "Not Configured",
        "last_activity": None, "detail": "No workflow platform connected yet. See /automation/status for the prepared webhook endpoint.",
    }


def _ai_status():
    # A real, cheap reachability check against Ollama (no inference) -- safe
    # to call on every status-panel view. Ollama is the sole LLM path now;
    # this replaced an earlier Bedrock-configuration-presence check.
    availability = ollama_client.check_availability()
    return {
        "service": "AI Assistant (Ollama)",
        "status": "Operational" if availability["ok"] else "Not Connected",
        "connection_state": (
            f"Reachable ({availability.get('mode')} mode, {availability.get('model')})"
            if availability["ok"] else availability.get("reason", "Unreachable")
        ),
        "last_activity": None,
        "detail": "Status reflects live daemon reachability, not a full model invocation.",
    }


def _ml_status():
    if not ML_ARTIFACTS_DIR.exists():
        return {
            "service": "ML", "status": "Not Trained", "connection_state": "No artifacts directory",
            "last_activity": None, "detail": "No model has been trained yet.",
        }
    version_dirs = sorted([p for p in ML_ARTIFACTS_DIR.iterdir() if p.is_dir()], key=lambda p: p.name)
    if not version_dirs:
        return {
            "service": "ML", "status": "Not Trained", "connection_state": "No trained model versions",
            "last_activity": None, "detail": "No model has been trained yet.",
        }
    latest = version_dirs[-1]
    metadata_path = latest / "metadata.json"
    training_timestamp = None
    if metadata_path.exists():
        try:
            training_timestamp = json.loads(metadata_path.read_text(encoding="utf-8")).get("training_timestamp")
        except (json.JSONDecodeError, OSError):
            training_timestamp = None
    return {
        "service": "ML", "status": "Shadow Mode (not live)", "connection_state": f"Latest model: {latest.name}",
        "last_activity": training_timestamp, "detail": "Trained baseline model available; not integrated into live recommendations.",
    }


def _simulation_engine_status(simulation_repo):
    simulations = simulation_repo.list_all()
    latest = max(simulations, key=lambda s: s.get("created_at", ""), default=None)
    return {
        "service": "Simulation Engine", "status": "Operational" if simulations else "No Activity Yet",
        "connection_state": f"{len(simulations)} simulation(s) recorded",
        "last_activity": latest.get("created_at") if latest else None,
        "detail": None,
    }


def _planning_engine_status(schedule_repo):
    schedules = schedule_repo.list_all()
    latest = max(schedules, key=lambda s: s.get("created_at", ""), default=None)
    return {
        "service": "Planning Engine", "status": "Operational" if schedules else "No Activity Yet",
        "connection_state": f"{len(schedules)} schedule(s) generated",
        "last_activity": latest.get("created_at") if latest else None,
        "detail": None,
    }


def get_infrastructure_status(simulation_repo=None, schedule_repo=None):
    simulation_repo = simulation_repo or ShiftSimulationRepository()
    schedule_repo = schedule_repo or WeeklyScheduleRecommendationRepository()

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "services": [
            _cloud_status(),
            _automation_status(),
            _ai_status(),
            _ml_status(),
            _simulation_engine_status(simulation_repo),
            _planning_engine_status(schedule_repo),
        ],
    }
