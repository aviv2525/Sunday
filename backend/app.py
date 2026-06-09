from tools.csv_to_documents import GENERATORS
from flask import Flask, request, jsonify, send_from_directory
from flask_cors import CORS
from dotenv import load_dotenv
from pathlib import Path
from io import StringIO, BytesIO
import boto3
import pandas as pd
import json
import os
import sys
# from tools.business_analysis_tools import get_promotion_candidates
from services.bedrock_agent_service import query_agent
sys.path.insert(0, str(Path(__file__).resolve().parent))


REACT_BUILD_DIR = os.path.join(os.path.dirname(__file__), "static", "react")


BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

app = Flask(__name__)
CORS(app)


@app.route("/ask", methods=["POST"])
def ask():
    try:
        data = request.get_json()
        question = data.get("question", "")

        if not question.strip():
            return jsonify({"error": "Question is required"}), 400

        answer = query_agent(question)
        return jsonify({
            "answer": answer
        })

    except Exception as e:
        return jsonify({
            "error": str(e)
        }), 500


@app.route("/debug/env")
def debug_env():
    return jsonify({
        "AWS_REGION": AWS_REGION,
        "S3_BUCKET_NAME": S3_BUCKET_NAME
    })


@app.route("/debug/pandas")
def debug_pandas():
    try:
        from tools.business_analysis_tools import get_promotion_candidates

        result = get_promotion_candidates()

        return jsonify({
            "message": "Pandas tool executed successfully",
            "promotion_candidates": result
        })

    except Exception as e:
        return jsonify({
            "error": str(e)
        }), 500


AWS_REGION = os.getenv("AWS_REGION", "us-east-1")
S3_BUCKET_NAME = os.getenv("S3_BUCKET_NAME", "user2-mid-project-bucket")


s3_client = boto3.client("s3", region_name=AWS_REGION)
lambda_client = boto3.client("lambda", region_name=AWS_REGION)


@app.route("/", defaults={"path": ""})
@app.route("/<path:path>")
def serve_react(path):
    if path and os.path.exists(os.path.join(REACT_BUILD_DIR, path)):
        return send_from_directory(REACT_BUILD_DIR, path)
    return send_from_directory(REACT_BUILD_DIR, "index.html")


@app.route("/generate-business-documents", methods=["POST", "GET"])
def generate_business_documents():
    try:
        from tools.csv_to_documents import (
            generate_promotion_document,
            generate_transfer_document,
            generate_schedule_document,
        )

        business_documents = {
            "promotion_recommendations.txt": generate_promotion_document(),
            "transfer_recommendations.txt": generate_transfer_document(),
            "schedule_recommendations.txt": generate_schedule_document(),
        }

        uploaded_documents = []

        for filename, text in business_documents.items():
            s3_client.put_object(
                Bucket=S3_BUCKET_NAME,
                Key=f"documents/{filename}",
                Body=text.encode("utf-8"),
                ContentType="text/plain",
            )
            uploaded_documents.append(f"documents/{filename}")

        return jsonify({
            "message": "Business insight documents generated and uploaded to S3",
            "uploaded_documents": uploaded_documents,
        })

    except Exception as e:
        return jsonify({"error": str(e)}), 500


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

                generator = GENERATORS.get(file_key)
                if generator:
                    df = pd.read_csv(StringIO(raw_bytes.decode("utf-8-sig")))
                    doc_text = generator(df)

                    s3_client.put_object(
                        Bucket=S3_BUCKET_NAME,
                        Key=f"documents/{file_key}.txt",
                        Body=doc_text.encode("utf-8"),
                        ContentType="text/plain",
                    )

                uploaded_files.append(file_key)
            else:
                missing_files.append(file_key)

        # Generate advanced business insight documents AFTER all CSVs are uploaded
        from tools.csv_to_documents import (
            generate_promotion_document,
            generate_transfer_document,
            generate_schedule_document,
        )

        business_documents = {
            "promotion_recommendations.txt": generate_promotion_document(),
            "transfer_recommendations.txt": generate_transfer_document(),
            "schedule_recommendations.txt": generate_schedule_document(),
        }

        for filename, text in business_documents.items():
            s3_client.put_object(
                Bucket=S3_BUCKET_NAME,
                Key=f"documents/{filename}",
                Body=text.encode("utf-8"),
                ContentType="text/plain",
            )

        return jsonify({
            "message": f"Uploaded {len(uploaded_files)} file(s) — raw CSV + text documents synced to S3.",
            "uploaded": uploaded_files,
            "missing": missing_files,
            "generated_business_documents": list(business_documents.keys()),
        })

    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/debug/agent")
def debug_agent():
    return jsonify({
        "BEDROCK_AGENT_ID": os.getenv("BEDROCK_AGENT_ID"),
        "BEDROCK_AGENT_ALIAS_ID": os.getenv("BEDROCK_AGENT_ALIAS_ID")
    })


@app.route("/employees/add", methods=["POST"])
def add_employee():
    try:
        data = request.get_json()

        required_fields = ["full_name", "gender", "age", "role", "branch_city"]
        missing = [f for f in required_fields if not data.get(
            f) and data.get(f) != 0]
        if missing:
            return jsonify({"error": "Missing required fields", "missing": missing}), 400

        payload = {
            "messageVersion": "1.0",
            "actionGroup": "ui_employee_management",
            "function": "add_employee-user2",
            "parameters": [
                {"name": "full_name",   "type": "string",
                    "value": str(data["full_name"])},
                {"name": "gender",      "type": "string",
                    "value": str(data["gender"])},
                {"name": "age",         "type": "number",
                    "value": str(int(data["age"]))},
                {"name": "role",        "type": "string",
                    "value": str(data["role"])},
                {"name": "branch_city", "type": "string",
                    "value": str(data["branch_city"])},
            ],
            "sessionAttributes": {},
            "promptSessionAttributes": {},
        }

        response = lambda_client.invoke(
            FunctionName="action_group_add_employee-user2-zqcod",
            InvocationType="RequestResponse",
            Payload=json.dumps(payload),
        )

        result = json.loads(response["Payload"].read())

        if response.get("FunctionError"):
            error_msg = result.get("errorMessage", "Lambda execution failed")
            return jsonify({"error": error_msg}), 500

        return jsonify({"message": "Employee added successfully", "lambda_result": result})

    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/branches", methods=["GET"])
def get_branches():
    try:
        obj = s3_client.get_object(
            Bucket=S3_BUCKET_NAME, Key="raw/branches.csv")
        csv_content = obj["Body"].read().decode("utf-8-sig")
        df = pd.read_csv(StringIO(csv_content))
        branches = df[["branch_id", "branch_city"]
                      ].drop_duplicates().sort_values("branch_id")
        return jsonify({"branches": branches.to_dict(orient="records")})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/employees", methods=["GET"])
def get_employees():
    try:
        s3_key = "raw/employees.csv"

        obj = s3_client.get_object(
            Bucket=S3_BUCKET_NAME,
            Key=s3_key
        )

        csv_content = obj["Body"].read().decode("utf-8-sig")
        df = pd.read_csv(StringIO(csv_content))
        df[df.select_dtypes(include="number").columns] = df.select_dtypes(
            include="number").fillna(0)
        df = df.fillna("")

        return jsonify({
            "employees": df.to_dict(orient="records")
        })

    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/agent/action/add-employee", methods=["POST"])
def agent_action_add_employee():
    """
    Bedrock Agent Action Group handler for adding an employee.
    Accepts both direct JSON and the Bedrock Action Group invocation format.
    """
    try:
        body = request.get_json()

        # Support Bedrock Action Group format: { "parameters": [{"name": ..., "value": ...}] }
        if "parameters" in body:
            params = {p["name"]: p["value"] for p in body["parameters"]}
        else:
            params = body

        required_fields = [
            "full_name", "gender", "age", "role",
            "branch_id", "branch_city", "tenure_months",
            "performance_score", "status",
        ]
        missing = [f for f in required_fields if f not in params]
        if missing:
            return jsonify({"error": "Missing fields", "missing_fields": missing}), 400

        s3_key = "raw/employees.csv"
        obj = s3_client.get_object(Bucket=S3_BUCKET_NAME, Key=s3_key)
        csv_content = obj["Body"].read().decode("utf-8-sig")
        df = pd.read_csv(StringIO(csv_content))

        next_id = int(df["employee_id"].max()) + 1
        new_employee = {
            "employee_id": next_id,
            "full_name": params["full_name"],
            "gender": params["gender"],
            "age": int(params["age"]),
            "role": params["role"],
            "branch_id": int(params["branch_id"]),
            "branch_city": params["branch_city"],
            "tenure_months": int(params["tenure_months"]),
            "performance_score": float(params["performance_score"]),
            "status": params["status"],
        }

        df = pd.concat([df, pd.DataFrame([new_employee])], ignore_index=True)
        csv_buffer = StringIO()
        df.to_csv(csv_buffer, index=False)
        s3_client.put_object(
            Bucket=S3_BUCKET_NAME,
            Key=s3_key,
            Body=csv_buffer.getvalue(),
            ContentType="text/csv",
        )

        return jsonify({
            "message": f"Employee '{params['full_name']}' added with ID {next_id}.",
            "employee": new_employee,
        })

    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/dashboard", methods=["GET"])
def get_dashboard_data():
    result = {}

    # Top products by revenue & profit (sales.csv)
    try:
        obj = s3_client.get_object(Bucket=S3_BUCKET_NAME, Key="raw/sales.csv")
        sales_df = pd.read_csv(StringIO(obj["Body"].read().decode("utf-8-sig")))

        grouped = (
            sales_df.groupby(["product_name", "category"])
            .agg(
                total_sales=("total_sales_ils", "sum"),
                total_profit=("gross_profit_ils", "sum"),
                quantity=("quantity", "sum"),
            )
            .reset_index()
        )

        result["top_by_sales"] = (
            grouped.sort_values("total_sales", ascending=False)
            .head(5)
            .to_dict(orient="records")
        )
        result["top_by_profit"] = (
            grouped.sort_values("total_profit", ascending=False)
            .head(5)
            .to_dict(orient="records")
        )
    except Exception:
        result["top_by_sales"] = []
        result["top_by_profit"] = []

    # Branch monthly revenue (branches.csv)
    try:
        obj = s3_client.get_object(Bucket=S3_BUCKET_NAME, Key="raw/branches.csv")
        branches_df = pd.read_csv(StringIO(obj["Body"].read().decode("utf-8-sig")))
        branch_data = (
            branches_df[["city", "monthly_revenue_ils", "employee_count"]]
            .sort_values("monthly_revenue_ils", ascending=False)
        )
        result["branch_revenue"] = branch_data.to_dict(orient="records")
    except Exception:
        result["branch_revenue"] = []

    # Employee status distribution (employees.csv)
    try:
        obj = s3_client.get_object(Bucket=S3_BUCKET_NAME, Key="raw/employees.csv")
        emp_df = pd.read_csv(StringIO(obj["Body"].read().decode("utf-8-sig")))
        emp_df = emp_df.fillna("")
        status_counts = emp_df["status"].str.lower().value_counts().reset_index()
        status_counts.columns = ["status", "count"]
        result["employee_status"] = status_counts.to_dict(orient="records")
        result["employee_total"] = len(emp_df)
    except Exception:
        result["employee_status"] = []
        result["employee_total"] = 0

    return jsonify(result)


@app.route("/uploads/status", methods=["GET"])
def uploads_status():
    try:
        required_files = [
            "branches", "employees", "products", "branch_inventory",
            "shifts", "shift_requests", "sales", "daily_branch_cash",
        ]
        response = s3_client.list_objects_v2(
            Bucket=S3_BUCKET_NAME, Prefix="raw/")
        existing_keys = {obj["Key"] for obj in response.get("Contents", [])}
        uploaded = [
            k for k in required_files if f"raw/{k}.csv" in existing_keys]
        return jsonify({"uploaded": uploaded, "count": len(uploaded), "total": len(required_files)})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/employees/<int:employee_id>", methods=["DELETE"])
def delete_employee(employee_id):
    try:
        s3_key = "raw/employees.csv"

        obj = s3_client.get_object(Bucket=S3_BUCKET_NAME, Key=s3_key)
        csv_content = obj["Body"].read().decode("utf-8-sig")
        df = pd.read_csv(StringIO(csv_content))

        if employee_id not in df["employee_id"].values:
            return jsonify({"error": "Employee not found"}), 404

        df = df[df["employee_id"] != employee_id]

        csv_buffer = StringIO()
        df.to_csv(csv_buffer, index=False)

        s3_client.put_object(
            Bucket=S3_BUCKET_NAME,
            Key=s3_key,
            Body=csv_buffer.getvalue(),
            ContentType="text/csv",
        )

        return jsonify({"message": f"Employee {employee_id} deleted successfully"})

    except Exception as e:
        return jsonify({"error": str(e)}), 500


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)
