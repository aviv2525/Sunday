from flask import Flask, request, jsonify, send_from_directory
from flask_cors import CORS
from dotenv import load_dotenv
from pathlib import Path
from io import BytesIO
import boto3
import logging
import os
import sys

# Must run before any repositories/services/agent import below -- several of
# those modules (e.g. agent/config.py) read env vars as module-level
# constants at import time, so loading .env any later leaves them frozen at
# their no-value defaults for the life of the process (confirmed live: this
# is why LANGFUSE_ENABLED was always False despite real keys in .env).
BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

# Diagnosability for the AI Agent: routing/tool-execution decisions are
# logged (agent.router / agent.tool_execution loggers) so a live-traffic
# issue -- "why did this question get no answer" -- is diagnosable from
# server output instead of re-deriving it by reading code every time.
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
from repositories.employee_repository import EmployeeRepository
from repositories.digital_twin_repository import DigitalTwinRepository
from repositories.weekly_schedule_recommendation_repository import WeeklyScheduleRecommendationRepository
from repositories.employee_chemistry_repository import EmployeeChemistryRepository
from repositories.exceptions import ItemNotFoundError
from services import branch_service
from services import employee_onboarding_service as onboarding
from services import weekly_performance_service as weekly_performance
from services import workforce_intelligence_service as workforce_intelligence
from services import shift_submission_service as shift_submissions
from services import weekly_scheduling_service as weekly_scheduling
from services import virtual_shift_simulation_service as shift_simulation
from services import platform_overview_service as platform_overview
from services import infrastructure_status_service as infrastructure_status
from services import cloud_sync_service as cloud_sync
from services import ai_assistant_service
from services import ai_context_builder
from services import n8n_eilat_agent_client
from agent import service as agent_service
sys.path.insert(0, str(Path(__file__).resolve().parent))


# Digital Twin fields surfaced alongside employee data. Kept as a small,
# explicit allowlist rather than exposing the full twin record on every
# employee row.
TWIN_SUMMARY_FIELDS = [
    "overall_twin_score",
    "profile_confidence",
    "preferred_shift",
    "sales_readiness_score",
    "customer_service_score",
    "reliability_score",
    "teamwork_score",
    "initiative_score",
]


def _twin_summary(twin):
    if not twin:
        return None
    return {field: twin.get(field) for field in TWIN_SUMMARY_FIELDS}


def _with_performance_score_alias(employee):
    """The frontend table reads `performance_score`; the Employees table
    (and the source employees.csv it was migrated from) stores this value
    as `calculated_performance_score`. Add the alias without removing the
    original field, for backward compatibility in both directions.
    """
    enriched = dict(employee)
    enriched["performance_score"] = employee.get("calculated_performance_score")
    return enriched


def _parse_employee_id(raw):
    try:
        return int(raw)
    except (TypeError, ValueError):
        return None


REACT_BUILD_DIR = os.path.join(os.path.dirname(__file__), "static", "react")


app = Flask(__name__)
CORS(app)


AWS_REGION = os.getenv("AWS_REGION", "us-east-1")
S3_BUCKET_NAME = os.getenv("S3_BUCKET_NAME", "user2-mid-project-bucket")


s3_client = boto3.client("s3", region_name=AWS_REGION)


@app.route("/", defaults={"path": ""})
@app.route("/<path:path>")
def serve_react(path):
    if path and os.path.exists(os.path.join(REACT_BUILD_DIR, path)):
        return send_from_directory(REACT_BUILD_DIR, path)
    return send_from_directory(REACT_BUILD_DIR, "index.html")


@app.route("/upload", methods=["POST"])
def upload_files():
    try:
        required_files = [
            "branches",
            "employees",
            "products",
            "branch_inventory",
            "shifts",
            "shift_requests",
            "sales",
            "daily_branch_cash",
        ]

        uploaded_files = []
        missing_files = []

        for file_key in required_files:
            file = request.files.get(file_key)

            if file and file.filename:
                raw_bytes = file.read()

                s3_client.upload_fileobj(
                    BytesIO(raw_bytes),
                    S3_BUCKET_NAME,
                    f"raw/{file_key}.csv",
                    ExtraArgs={"ContentType": "text/csv"},
                )

                uploaded_files.append(file_key)
            else:
                missing_files.append(file_key)

        return jsonify({
            "message": f"Uploaded {len(uploaded_files)} file(s) to S3.",
            "uploaded": uploaded_files,
            "missing": missing_files,
        })

    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/branches", methods=["GET"])
def get_branches():
    try:
        branches = branch_service.list_branches()
        return jsonify({
            "branches": [
                {"branch_id": b["branch_id"], "branch_city": b["branch_city"]}
                for b in branches
            ]
        })
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/employees", methods=["GET"])
def get_employees():
    try:
        employee_repo = EmployeeRepository()
        twin_repo = DigitalTwinRepository()

        employees = employee_repo.list_all()
        twins_by_id = {twin["employee_id"]: twin for twin in twin_repo.list_all()}

        result = []
        for employee in employees:
            enriched = _with_performance_score_alias(employee)
            summary = _twin_summary(twins_by_id.get(employee["employee_id"]))
            if summary is not None:
                enriched.update(summary)
            result.append(enriched)

        return jsonify({"employees": result})

    except Exception as e:
        return jsonify({"error": f"Failed to load employees from DynamoDB: {e}"}), 503


@app.route("/employees/<employee_id>", methods=["GET"])
def get_employee_detail(employee_id):
    parsed_id = _parse_employee_id(employee_id)
    if parsed_id is None:
        return jsonify({"error": "Invalid employee_id; must be an integer"}), 400

    try:
        employee_repo = EmployeeRepository()
        twin_repo = DigitalTwinRepository()

        employee = employee_repo.get(parsed_id)
        if employee is None:
            return jsonify({"error": f"Employee {parsed_id} not found"}), 404

        twin = twin_repo.get(parsed_id)

        return jsonify({
            "employee": _with_performance_score_alias(employee),
            "digital_twin_summary": _twin_summary(twin),
        })

    except Exception as e:
        return jsonify({"error": f"Failed to load employee from DynamoDB: {e}"}), 503


@app.route("/employees/<employee_id>/twin", methods=["GET"])
def get_employee_twin(employee_id):
    parsed_id = _parse_employee_id(employee_id)
    if parsed_id is None:
        return jsonify({"error": "Invalid employee_id; must be an integer"}), 400

    try:
        employee_repo = EmployeeRepository()
        twin_repo = DigitalTwinRepository()

        if not employee_repo.exists(parsed_id):
            return jsonify({"error": f"Employee {parsed_id} not found"}), 404

        twin = twin_repo.get(parsed_id)
        if twin is None:
            return jsonify({"error": f"Digital twin not found for employee {parsed_id}"}), 404

        return jsonify({"digital_twin": twin})

    except Exception as e:
        return jsonify({"error": f"Failed to load digital twin from DynamoDB: {e}"}), 503


@app.route("/onboarding/questionnaire", methods=["GET"])
def get_onboarding_questionnaire():
    try:
        return jsonify(onboarding.get_questionnaire_catalog_response())
    except Exception as e:
        return jsonify({"error": f"Failed to load questionnaire catalog: {e}"}), 503


@app.route("/onboarding/start", methods=["POST"])
def start_onboarding_route():
    data = request.get_json(silent=True) or {}
    try:
        result = onboarding.start_onboarding(data)
        return jsonify(result), 201
    except onboarding.OnboardingValidationError as e:
        return jsonify({"error": "Invalid employee details", "errors": e.errors}), 400
    except Exception as e:
        return jsonify({"error": f"Failed to start onboarding: {e}"}), 503


@app.route("/onboarding/<employee_id>/answers", methods=["POST"])
def submit_onboarding_answers_route(employee_id):
    parsed_id = _parse_employee_id(employee_id)
    if parsed_id is None:
        return jsonify({"error": "Invalid employee_id; must be an integer"}), 400

    data = request.get_json(silent=True) or {}
    answers = data.get("answers")

    try:
        result = onboarding.submit_questionnaire_answers(parsed_id, answers)
        return jsonify(result), 200
    except onboarding.OnboardingValidationError as e:
        return jsonify({"error": "Invalid questionnaire submission", "errors": e.errors}), 400
    except onboarding.OnboardingNotFoundError as e:
        return jsonify({"error": str(e)}), 404
    except onboarding.OnboardingConflictError as e:
        return jsonify({"error": str(e)}), 409
    except onboarding.OnboardingTransactionError as e:
        return jsonify({"error": f"Failed to persist onboarding: {e}"}), 503
    except Exception as e:
        return jsonify({"error": f"Failed to submit questionnaire: {e}"}), 503


@app.route("/weekly-performance/import", methods=["POST"])
def import_weekly_performance_route():
    """Upload a CSV of actual completed shifts for a finished week. Stores
    per-(employee, shift) performance records and recalculates the Digital
    Twin of every affected employee. See services/weekly_performance_service
    for the full consistency model and scoring formulas.
    """
    file = request.files.get("file")
    if not file or not file.filename:
        return jsonify({"error": "A CSV file is required (field name: file)"}), 400

    file_bytes = file.read()

    try:
        result = weekly_performance.import_weekly_performance(file_bytes)
        return jsonify(result), 200
    except weekly_performance.WeeklyPerformanceDuplicateBatchError as e:
        return jsonify({
            "status": "duplicate",
            "batch_id": e.batch_id,
            "message": "This file has already been imported.",
            "previously_processed_at": e.processed_at,
        }), 409
    except weekly_performance.WeeklyPerformanceValidationError as e:
        return jsonify({"status": "rejected", "errors": e.errors}), 400
    except Exception as e:
        return jsonify({"error": f"Failed to import weekly performance data: {e}"}), 503


@app.route("/shift-submissions/upload", methods=["POST"])
def shift_submissions_upload_route():
    """Upload a weekly shift-submission CSV (employee_id, date, shift_type,
    available). Validates and stores rows immediately, but the batch stays
    "pending_review" until confirmed -- see services/shift_submission_service.
    """
    file = request.files.get("file")
    if not file or not file.filename:
        return jsonify({"error": "A CSV file is required (field name: file)"}), 400

    file_bytes = file.read()
    uploaded_by = request.form.get("uploaded_by")

    try:
        batch = shift_submissions.upload_submissions(
            file_bytes, filename=file.filename, uploaded_by=uploaded_by
        )
        return jsonify(batch), 200
    except shift_submissions.ShiftSubmissionDuplicateBatchError as e:
        return jsonify({
            "status": "duplicate",
            "batch_id": e.batch_id,
            "message": "This file has already been uploaded.",
            "previously_uploaded_at": e.uploaded_at,
        }), 409
    except shift_submissions.ShiftSubmissionValidationError as e:
        return jsonify({"status": "rejected", "errors": e.errors}), 400
    except Exception as e:
        return jsonify({"error": f"Failed to upload shift submissions: {e}"}), 503


@app.route("/shift-submissions", methods=["GET"])
def shift_submissions_list_route():
    try:
        return jsonify({"batches": shift_submissions.list_batches()})
    except Exception as e:
        return jsonify({"error": f"Failed to list shift submission batches: {e}"}), 503


@app.route("/shift-submissions/<batch_id>", methods=["GET"])
def shift_submissions_detail_route(batch_id):
    try:
        return jsonify(shift_submissions.get_batch(batch_id))
    except shift_submissions.ShiftSubmissionNotFoundError as e:
        return jsonify({"error": str(e)}), 404
    except Exception as e:
        return jsonify({"error": f"Failed to load shift submission batch: {e}"}), 503


@app.route("/shift-submissions/<batch_id>/confirm", methods=["POST"])
def shift_submissions_confirm_route(batch_id):
    try:
        return jsonify(shift_submissions.confirm_batch(batch_id))
    except shift_submissions.ShiftSubmissionNotFoundError as e:
        return jsonify({"error": str(e)}), 404
    except shift_submissions.ShiftSubmissionConflictError as e:
        return jsonify({"error": str(e)}), 409
    except Exception as e:
        return jsonify({"error": f"Failed to confirm shift submission batch: {e}"}), 503


@app.route("/weekly-schedules/generate", methods=["POST"])
def weekly_schedules_generate_route():
    """Generate the 2 required weekly schedule alternatives (Optimal
    Balanced / Financial Balanced) for one branch from a CONFIRMED
    shift-submission batch. See services/weekly_scheduling_service for
    constraints and scoring.
    """
    data = request.get_json(silent=True) or {}

    try:
        result = weekly_scheduling.generate_schedules(data)
        return jsonify(result), 200
    except weekly_scheduling.WeeklySchedulingValidationError as e:
        return jsonify({"error": "Invalid weekly schedule request", "errors": e.errors}), 400
    except weekly_scheduling.WeeklySchedulingNotFoundError as e:
        return jsonify({"error": str(e)}), 404
    except weekly_scheduling.WeeklySchedulingConflictError as e:
        return jsonify({"error": str(e)}), 409
    except Exception as e:
        return jsonify({"error": f"Failed to generate weekly schedules: {e}"}), 503


@app.route("/weekly-schedules/cycles", methods=["GET"])
def weekly_schedules_list_cycles_route():
    try:
        return jsonify({"scheduling_cycles": weekly_scheduling.list_cycles()})
    except Exception as e:
        return jsonify({"error": f"Failed to list scheduling cycles: {e}"}), 503


@app.route("/weekly-schedules/cycles/<scheduling_cycle_id>", methods=["GET"])
def weekly_schedules_get_cycle_route(scheduling_cycle_id):
    try:
        return jsonify(weekly_scheduling.get_cycle_with_schedules(scheduling_cycle_id))
    except weekly_scheduling.WeeklySchedulingNotFoundError as e:
        return jsonify({"error": str(e)}), 404
    except Exception as e:
        return jsonify({"error": f"Failed to load scheduling cycle: {e}"}), 503


@app.route("/weekly-schedules/<schedule_id>", methods=["GET"])
def weekly_schedules_get_schedule_route(schedule_id):
    try:
        return jsonify(weekly_scheduling.get_schedule(schedule_id))
    except weekly_scheduling.WeeklySchedulingNotFoundError as e:
        return jsonify({"error": str(e)}), 404
    except Exception as e:
        return jsonify({"error": f"Failed to load schedule: {e}"}), 503


@app.route("/weekly-schedules/<schedule_id>/select", methods=["POST"])
def weekly_schedules_select_route(schedule_id):
    data = request.get_json(silent=True) or {}
    try:
        return jsonify(weekly_scheduling.select_schedule(schedule_id, selected_by=data.get("selected_by")))
    except weekly_scheduling.WeeklySchedulingNotFoundError as e:
        return jsonify({"error": str(e)}), 404
    except Exception as e:
        return jsonify({"error": f"Failed to select schedule: {e}"}), 503


@app.route("/weekly-schedules/<schedule_id>/export", methods=["GET"])
def weekly_schedules_export_route(schedule_id):
    """CSV export (default) or JSON export of one schedule, ready for
    download / future n8n publication. See ?format=json for the JSON form.
    """
    export_format = request.args.get("format", "csv").lower()
    try:
        if export_format == "json":
            return jsonify(weekly_scheduling.get_schedule(schedule_id))

        csv_text, filename = weekly_scheduling.export_schedule_csv(schedule_id)
        return (
            csv_text,
            200,
            {
                "Content-Type": "text/csv; charset=utf-8",
                "Content-Disposition": f'attachment; filename="{filename}"',
            },
        )
    except weekly_scheduling.WeeklySchedulingNotFoundError as e:
        return jsonify({"error": str(e)}), 404
    except Exception as e:
        return jsonify({"error": f"Failed to export schedule: {e}"}), 503


@app.route("/virtual-shift-simulation/run", methods=["POST"])
def virtual_shift_simulation_run_route():
    """Run a Virtual Shift Simulation against an uploaded shifts.csv. See
    services/virtual_shift_simulation_service for validation, availability
    conflict detection, and the deterministic scoring formulas. If any
    assignment conflicts with confirmed shift-submission availability, the
    response comes back with status "pending_confirmation" and a list of
    conflicts -- POST the /resolve endpoint to continue.
    """
    file = request.files.get("file")
    if not file or not file.filename:
        return jsonify({"error": "A CSV file is required (field name: file)"}), 400

    file_bytes = file.read()
    uploaded_by = request.form.get("uploaded_by")

    try:
        result = shift_simulation.run_simulation(
            file_bytes=file_bytes, filename=file.filename, uploaded_by=uploaded_by,
        )
        return jsonify(result), 200
    except shift_simulation.SimulationValidationError as e:
        return jsonify({"status": "rejected", "errors": e.errors}), 400
    except Exception as e:
        return jsonify({"error": f"Failed to run simulation: {e}"}), 503


@app.route("/virtual-shift-simulation/run-from-schedule/<schedule_id>", methods=["POST"])
def virtual_shift_simulation_run_from_schedule_route(schedule_id):
    """Run a simulation directly from a stored WeeklyScheduleRecommendation
    -- internally converted to the exact same CSV bytes export_schedule_csv
    would produce, so it goes through the identical validation/simulation
    path as a raw upload.
    """
    data = request.get_json(silent=True) or {}
    try:
        result = shift_simulation.run_simulation(
            schedule_id=schedule_id, uploaded_by=data.get("uploaded_by"),
        )
        return jsonify(result), 200
    except shift_simulation.SimulationNotFoundError as e:
        return jsonify({"error": str(e)}), 404
    except shift_simulation.SimulationValidationError as e:
        return jsonify({"status": "rejected", "errors": e.errors}), 400
    except Exception as e:
        return jsonify({"error": f"Failed to run simulation: {e}"}), 503


@app.route("/virtual-shift-simulation", methods=["GET"])
def virtual_shift_simulation_list_route():
    try:
        return jsonify({"simulations": shift_simulation.list_simulations()})
    except Exception as e:
        return jsonify({"error": f"Failed to list simulations: {e}"}), 503


@app.route("/virtual-shift-simulation/<simulation_id>", methods=["GET"])
def virtual_shift_simulation_get_route(simulation_id):
    try:
        return jsonify(shift_simulation.get_simulation(simulation_id))
    except shift_simulation.SimulationNotFoundError as e:
        return jsonify({"error": str(e)}), 404
    except Exception as e:
        return jsonify({"error": f"Failed to load simulation: {e}"}), 503


@app.route("/virtual-shift-simulation/<simulation_id>/resolve", methods=["POST"])
def virtual_shift_simulation_resolve_route(simulation_id):
    """Approve some/all pending availability conflicts (or cancel). Once
    every conflict on the simulation has been approved -- across one or
    more calls -- the simulation computes and its status flips to
    "completed"; otherwise the updated approval progress is returned.
    """
    data = request.get_json(silent=True) or {}
    try:
        result = shift_simulation.resolve_simulation(
            simulation_id,
            approve_conflict_ids=data.get("approve_conflict_ids"),
            cancel=bool(data.get("cancel")),
        )
        return jsonify(result), 200
    except shift_simulation.SimulationNotFoundError as e:
        return jsonify({"error": str(e)}), 404
    except shift_simulation.SimulationConflictError as e:
        return jsonify({"error": str(e)}), 409
    except shift_simulation.SimulationValidationError as e:
        return jsonify({"error": "Invalid resolve request", "errors": e.errors}), 400
    except Exception as e:
        return jsonify({"error": f"Failed to resolve simulation: {e}"}), 503


@app.route("/virtual-shift-simulation/<simulation_id>/apply-corrections", methods=["POST"])
def virtual_shift_simulation_apply_corrections_route(simulation_id):
    """Resolve a "needs_correction" simulation (an unknown employee_id
    blocked the whole run) by accepting some/all suggested corrections --
    a manager who prefers to fix the CSV by hand can just re-upload instead
    of calling this at all. Once every unknown-employee row is corrected,
    across one or more calls, the simulation re-validates and proceeds
    (either straight to "completed" or "pending_confirmation" if that
    surfaces availability conflicts).
    """
    data = request.get_json(silent=True) or {}
    try:
        result = shift_simulation.apply_corrections(
            simulation_id,
            corrections=data.get("corrections"),
            accept_all_suggestions=bool(data.get("accept_all_suggestions")),
            cancel=bool(data.get("cancel")),
        )
        return jsonify(result), 200
    except shift_simulation.SimulationNotFoundError as e:
        return jsonify({"error": str(e)}), 404
    except shift_simulation.SimulationConflictError as e:
        return jsonify({"error": str(e)}), 409
    except shift_simulation.SimulationValidationError as e:
        return jsonify({"error": "Invalid correction request", "errors": e.errors}), 400
    except Exception as e:
        return jsonify({"error": f"Failed to apply corrections: {e}"}), 503


@app.route("/platform/overview", methods=["GET"])
def platform_overview_route():
    """Real KPIs + recent activity + compact system status for Sunday's
    landing dashboard. See services/platform_overview_service.py -- every
    field is a direct read or simple aggregation, never fabricated.
    """
    try:
        return jsonify(platform_overview.get_platform_overview())
    except Exception as e:
        return jsonify({"error": f"Failed to load platform overview: {e}"}), 503


@app.route("/platform/infrastructure-status", methods=["GET"])
def infrastructure_status_route():
    """Real status/last-activity/connection-state for Sunday's 6
    subsystems (Cloud, Automation, AI, ML, Simulation Engine, Planning
    Engine). No fake health indicators -- see services/infrastructure_
    status_service.py for exactly what each check measures.
    """
    try:
        return jsonify(infrastructure_status.get_infrastructure_status())
    except Exception as e:
        return jsonify({"error": f"Failed to load infrastructure status: {e}"}), 503


@app.route("/cloud-sync/bucket-info", methods=["GET"])
def cloud_sync_bucket_info_route():
    try:
        return jsonify(cloud_sync.get_bucket_info())
    except Exception as e:
        return jsonify({"error": f"Failed to load bucket info: {e}"}), 503


@app.route("/cloud-sync/files", methods=["GET"])
def cloud_sync_files_route():
    try:
        files, error = cloud_sync.list_synced_files()
        if error:
            return jsonify({"error": error}), 503
        return jsonify({"files": files})
    except Exception as e:
        return jsonify({"error": f"Failed to list synced files: {e}"}), 503


@app.route("/cloud-sync/history", methods=["GET"])
def cloud_sync_history_route():
    try:
        history, error = cloud_sync.get_sync_history()
        if error:
            return jsonify({"error": error}), 503
        return jsonify({
            "history": history,
            "note": "S3 versioning is not enabled on this bucket -- only the latest sync per file is available, not a full event log.",
        })
    except Exception as e:
        return jsonify({"error": f"Failed to load sync history: {e}"}), 503


@app.route("/automation/status", methods=["GET"])
def automation_status_route():
    """Honest "not yet connected" status -- prepared for a future n8n
    integration, per Step 15. webhook_url is real (the route below exists
    and responds), but no workflow platform is connected to it yet.
    """
    return jsonify({
        "status": "not_connected",
        "workflows": [],
        "webhook_url": "/automation/webhook",
        "last_execution": None,
        "execution_history": [],
        "automation_health": "not_configured",
    })


@app.route("/automation/webhook", methods=["POST"])
def automation_webhook_route():
    """Real, reachable endpoint a future n8n workflow can point to. Accepts
    and acknowledges any payload but takes no action yet -- automation
    logic is explicitly out of scope until a future step is approved.
    """
    return jsonify({
        "status": "received",
        "processed": False,
        "message": "Webhook received. Automation integration is not yet implemented -- no action was taken.",
    }), 200


@app.route("/ai-assistant/status", methods=["GET"])
def ai_assistant_status_route():
    """Real, cheap reachability check against the local Ollama server --
    no inference is run. Powers the frontend's "online/offline" indicator.
    """
    return jsonify(ai_assistant_service.status())


@app.route("/ai-assistant/context-options", methods=["GET"])
def ai_assistant_context_options_route():
    """Real, current selectable entities for the context picker (recent
    employees, scheduling cycles, simulations) -- never hardcoded, so the
    picker always reflects the platform's actual current data.
    """
    try:
        employees = EmployeeRepository().list_all()
        cycles = weekly_scheduling.list_cycles()
        schedules = WeeklyScheduleRecommendationRepository().list_all()
        simulations = shift_simulation.list_simulations()
        return jsonify({
            "employees": [
                {"employee_id": e["employee_id"], "full_name": e["full_name"]}
                for e in sorted(employees, key=lambda e: e["full_name"])
            ],
            "cycles": [
                {"scheduling_cycle_id": c["scheduling_cycle_id"], "branch_city": c.get("branch_city"), "week_start": c.get("week_start")}
                for c in cycles[:20]
            ],
            "schedules": [
                {"schedule_id": s["schedule_id"], "label": s.get("label"), "branch_city": s.get("branch_city")}
                for s in sorted(schedules, key=lambda s: s.get("created_at", ""), reverse=True)[:20]
            ],
            "simulations": [
                {"simulation_id": s["simulation_id"], "status": s.get("status"), "created_at": s.get("created_at")}
                for s in simulations[:20]
            ],
        })
    except Exception as e:
        return jsonify({"error": f"Failed to load context options: {e}"}), 503


@app.route("/ai-assistant/ask", methods=["POST"])
def ai_assistant_ask_route():
    """Ask the local Ollama-backed AI Assistant a question, grounded in a
    real platform data context. See services/ai_assistant_service.py --
    this route never raises past a 400/503; Ollama being unavailable is a
    normal, handled outcome (200 with ok: False), not a server error.
    """
    body = request.get_json(silent=True) or {}
    question = body.get("question", "")
    if not question or not str(question).strip():
        return jsonify({"error": "question is required"}), 400

    context_type = body.get("context_type", "platform")
    if context_type not in ai_context_builder.CONTEXT_TYPES:
        return jsonify({"error": f"context_type must be one of {ai_context_builder.CONTEXT_TYPES}"}), 400

    result = ai_assistant_service.ask(
        question=question,
        context_type=context_type,
        context_id=body.get("context_id"),
        conversation_history=body.get("conversation_history"),
    )
    return jsonify(result)


@app.route("/employee-chemistry", methods=["GET"])
def employee_chemistry_list_route():
    """Read-only listing of the EmployeeChemistry runtime entity -- powers
    the frontend's Employee Chemistry page. Optional branch_city/weekday
    query params filter the same way the AI Agent's GetEmployeeChemistry
    tool and the Planning Engine's chemistry lookup already do.
    """
    branch_city = request.args.get("branch_city")
    weekday = request.args.get("weekday")
    records = EmployeeChemistryRepository().list_all()
    if branch_city:
        records = [r for r in records if r.get("branch_city") == branch_city]
    if weekday:
        records = [r for r in records if r.get("weekday") == weekday]
    return jsonify({"chemistry": records})


@app.route("/ai-agent/status", methods=["GET"])
def ai_agent_status_route():
    """Real, cheap reachability check for the LangGraph agent's model
    provider (Ollama Cloud by default) -- no inference is run.
    """
    return jsonify(agent_service.status())


@app.route("/ai-agent/chat", methods=["POST"])
def ai_agent_chat_route():
    """The LangGraph agent's single entry point: Input Guardrail ->
    Deterministic Router -> Tool Execution -> Response Synthesis -> Output
    Guardrail (Trace and Evaluation) -> Final Response. See agent/graph.py.
    Never raises past a 400 -- an unavailable model provider or a blocked
    input is a normal, handled outcome (200), not a server error.
    """
    body = request.get_json(silent=True) or {}
    question = body.get("question", "")
    if not question or not str(question).strip():
        return jsonify({"error": "question is required"}), 400

    try:
        result = agent_service.ask(
            question=question,
            session_id=body.get("session_id"),
            branch_id=body.get("branch_id"),
            selected_week=body.get("selected_week"),
        )
        return jsonify(result)
    except Exception as e:
        return jsonify({"error": f"AI Agent request failed: {e}"}), 503


branch_agent_logger = logging.getLogger("agent.branch_router")

# User-facing text for ANY branch-agent failure (n8n unreachable, workflow
# error, disabled/unconfigured, timeout, bad response shape, etc.) -- the
# real reason is always logged server-side (see below) for debugging, but
# users see this friendly, non-technical message instead of a raw error like
# "HTTP 500: {\"message\":\"Error in workflow\"}".
BRANCH_AGENT_ERROR_MESSAGE = (
    "The service is receiving too many requests right now. Sorry -- looks "
    "like we're out of tokens. We can continue using the local model instead."
)


@app.route("/ai-agent/eilat", methods=["POST"])
def ai_agent_eilat_route():
    """Legacy, Eilat-only entry point -- kept working for backward
    compatibility. New frontend code should prefer POST /ai-agent/branch
    with {"agent": "eilat", ...} below; this route is a fixed-agent shortcut
    over the same shared n8n client. Entirely separate from /ai-agent/chat
    above: no automatic routing/intent classification decides this, and the
    LangGraph agent's own behavior is unchanged.
    See services/n8n_eilat_agent_client.py.
    """
    body = request.get_json(silent=True) or {}
    question = body.get("question", "")
    if not question or not str(question).strip():
        return jsonify({"error": "question is required"}), 400

    branch_agent_logger.info("agent selected=eilat route=/ai-agent/eilat (legacy)")

    result = n8n_eilat_agent_client.ask(
        agent="eilat",
        question=question,
        session_id=body.get("session_id"),
        branch_id=body.get("branch_id"),
        selected_week=body.get("selected_week"),
    )
    if not result.get("ok"):
        branch_agent_logger.warning("agent=eilat route=/ai-agent/eilat (legacy) failed: %s", result.get("reason"))
        return jsonify({"error": BRANCH_AGENT_ERROR_MESSAGE}), 503

    return jsonify({
        "answer": result["answer"],
        "model": n8n_eilat_agent_client.model_label("eilat"),
        "mode": "n8n",
        "session_id": body.get("session_id"),
    })


@app.route("/ai-agent/branch", methods=["POST"])
def ai_agent_branch_route():
    """Generic branch-specialist entry point backing the frontend's assistant
    selector: POST {"agent": "eilat"|"jerusalem"|"beersheva", "question": ...}.
    Converts to the "@<agent> <question>" format n8n's shared agent-router
    webhook expects and reuses the same client as the legacy /ai-agent/eilat
    route above (kept for backward compatibility). Entirely separate from
    /ai-agent/chat: no automatic routing/intent classification decides this,
    and the LangGraph agent's own behavior is unchanged.
    See services/n8n_eilat_agent_client.py.
    """
    body = request.get_json(silent=True) or {}
    agent = str(body.get("agent", "")).strip().lower()
    question = body.get("question", "")

    if agent not in n8n_eilat_agent_client.VALID_BRANCH_AGENTS:
        return jsonify({"error": f"agent must be one of {list(n8n_eilat_agent_client.VALID_BRANCH_AGENTS)}"}), 400
    if not question or not str(question).strip():
        return jsonify({"error": "question is required"}), 400

    branch_agent_logger.info("agent selected=%s route=/ai-agent/branch", agent)

    result = n8n_eilat_agent_client.ask(
        agent=agent,
        question=question,
        session_id=body.get("session_id"),
        branch_id=body.get("branch_id"),
        selected_week=body.get("selected_week"),
    )
    if not result.get("ok"):
        branch_agent_logger.warning("agent=%s route=/ai-agent/branch failed: %s", agent, result.get("reason"))
        return jsonify({"error": BRANCH_AGENT_ERROR_MESSAGE}), 503

    return jsonify({
        "answer": result["answer"],
        "model": n8n_eilat_agent_client.model_label(agent),
        "mode": "n8n",
        "session_id": body.get("session_id"),
    })


@app.route("/dashboard/workforce-intelligence", methods=["GET"])
def get_workforce_intelligence_route():
    """Aggregated Workforce Intelligence / Digital Workforce Health data
    for the Command Center dashboard. Read-only over Employees/DigitalTwins/
    ImportBatches -- see services/workforce_intelligence_service for the
    exact formulas. Does not touch onboarding, weekly-performance import,
    or the Step 9 recommendation engine.
    """
    try:
        return jsonify(workforce_intelligence.get_workforce_intelligence())
    except Exception as e:
        return jsonify({"error": f"Failed to load workforce intelligence: {e}"}), 503


@app.route("/employees/<int:employee_id>", methods=["DELETE"])
def delete_employee(employee_id):
    """Soft delete only: sets status=inactive and updated_at. Questionnaire
    answers and Digital Twin history are preserved -- historical employee
    data is never hard-deleted.
    """
    try:
        EmployeeRepository().soft_delete(employee_id)
        return jsonify({"message": f"Employee {employee_id} marked inactive"})
    except ItemNotFoundError:
        return jsonify({"error": "Employee not found"}), 404
    except Exception as e:
        return jsonify({"error": f"Failed to deactivate employee in DynamoDB: {e}"}), 503


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)
