from flask import Flask, render_template, request, jsonify
import os
import pandas as pd
from google import genai
from google.genai import types
from dotenv import load_dotenv

load_dotenv()

app = Flask(__name__)

UPLOAD_FOLDER = "uploads"
os.makedirs(UPLOAD_FOLDER, exist_ok=True)
app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER

client = genai.Client(api_key=os.getenv("GEMINI_API_KEY"))
GEMINI_MODEL = "gemini-2.5-flash"

TOOLS_DEF = types.Tool(
    function_declarations=[
        types.FunctionDeclaration(
            name="get_employees",
            description="Returns the full list of employees with their roles, phone numbers, and hire dates.",
            parameters=types.Schema(type=types.Type.OBJECT, properties={})
        ),
        types.FunctionDeclaration(
            name="get_work_schedule",
            description="Returns the weekly work schedule. Optionally filter by day of week or employee name.",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "day": types.Schema(type=types.Type.STRING, description="Day of week, e.g. Monday, Wednesday"),
                    "employee_name": types.Schema(type=types.Type.STRING, description="Partial or full employee name")
                }
            )
        ),
        types.FunctionDeclaration(
            name="get_shift_requests",
            description="Returns all employee shift requests (days off, swaps, early leaves).",
            parameters=types.Schema(type=types.Type.OBJECT, properties={})
        ),
        types.FunctionDeclaration(
            name="get_daily_sales",
            description="Returns daily sales and cash register data. Optionally filter by employee name or date.",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "employee_name": types.Schema(type=types.Type.STRING, description="Partial or full employee name"),
                    "date": types.Schema(type=types.Type.STRING, description="Date in YYYY-MM-DD format")
                }
            )
        ),
        types.FunctionDeclaration(
            name="get_products",
            description="Returns the product catalog with categories, cost prices, and sale prices.",
            parameters=types.Schema(type=types.Type.OBJECT, properties={})
        )
    ]
)

SYSTEM_PROMPT = """You are SalesInsight AI, an intelligent business analytics assistant for a retail clothing store.
You help store managers make data-driven decisions about scheduling, sales performance, and cash management.

You have access to tools that fetch live data from the store's CSV files:
- Employee records
- Weekly work schedules
- Shift requests
- Daily sales and cash register logs
- Product catalog

Always call the relevant tool(s) before answering. Be specific and actionable.
When you reference numbers, clearly show the data behind your conclusion.
If a CSV file is missing or empty, mention it and suggest uploading it."""


def load_csv(filename):
    path = os.path.join(UPLOAD_FOLDER, filename)
    if not os.path.exists(path):
        return None
    df = pd.read_csv(path)
    return df if not df.empty else None


def execute_tool(name, tool_input):
    if name == "get_employees":
        df = load_csv("employees.csv")
        return df.to_string(index=False) if df is not None else "employees.csv not found. Please upload it."

    if name == "get_work_schedule":
        df = load_csv("work_schedule.csv")
        if df is None:
            return "work_schedule.csv not found. Please upload it."
        day = tool_input.get("day", "")
        emp = tool_input.get("employee_name", "")
        if day:
            df = df[df["day"].str.lower() == day.lower()]
        if emp:
            df = df[df["employee_name"].str.lower().str.contains(emp.lower(), na=False)]
        return df.to_string(index=False) if not df.empty else "No matching schedule entries found."

    if name == "get_shift_requests":
        df = load_csv("shift_requests.csv")
        return df.to_string(index=False) if df is not None else "shift_requests.csv not found. Please upload it."

    if name == "get_daily_sales":
        df = load_csv("daily_sales_cash.csv")
        if df is None:
            return "daily_sales_cash.csv not found. Please upload it."
        emp = tool_input.get("employee_name", "")
        date = tool_input.get("date", "")
        if emp:
            df = df[df["employee_name"].str.lower().str.contains(emp.lower(), na=False)]
        if date:
            df = df[df["date"] == date]
        return df.to_string(index=False) if not df.empty else "No matching sales records found."

    if name == "get_products":
        df = load_csv("products.csv")
        return df.to_string(index=False) if df is not None else "products.csv not found. Please upload it."

    return f"Unknown tool: {name}"


@app.route("/")
def index():
    return render_template("index.html")


EMPLOYEE_ROLES = ["Sales Associate", "Cashier", "Store Manager"]


@app.route("/roles", methods=["GET"])
def get_roles():
    return jsonify({"roles": EMPLOYEE_ROLES})


@app.route("/add_employee", methods=["POST"])
def add_employee():
    data = request.get_json()
    name = data.get("name", "").strip()
    role = data.get("role", "").strip()
    phone = data.get("phone", "").strip()
    hire_date = data.get("hire_date", "").strip()

    if not name or not role or not hire_date:
        return jsonify({"success": False, "message": "Name, role and hire date are required."}), 400

    if role not in EMPLOYEE_ROLES:
        return jsonify({"success": False, "message": "Invalid role."}), 400

    csv_path = os.path.join(UPLOAD_FOLDER, "employees.csv")

    if os.path.exists(csv_path):
        df = pd.read_csv(csv_path)
        new_id = int(df["employee_id"].max()) + 1
    else:
        df = pd.DataFrame(columns=["employee_id", "name", "role", "phone", "hire_date"])
        new_id = 1

    new_row = {"employee_id": new_id, "name": name, "role": role, "phone": phone, "hire_date": hire_date}
    df = pd.concat([df, pd.DataFrame([new_row])], ignore_index=True)
    df.to_csv(csv_path, index=False)

    return jsonify({"success": True, "message": f"{name} added successfully (ID: {new_id}).", "employee_id": new_id})


@app.route("/upload", methods=["POST"])
def upload_files():
    required_files = ["employees", "products", "work_schedule", "shift_requests", "daily_sales_cash"]
    uploaded = []
    for key in required_files:
        file = request.files.get(key)
        if file:
            file.save(os.path.join(app.config["UPLOAD_FOLDER"], f"{key}.csv"))
            uploaded.append(key)
    return jsonify({"message": "Files uploaded successfully", "uploaded_files": uploaded})


@app.route("/ask", methods=["POST"])
def ask():
    data = request.get_json()
    question = data.get("question", "").strip()
    if not question:
        return jsonify({"answer": "Please enter a question.", "tools_used": []})

    tools_used = []
    contents = [types.Content(role="user", parts=[types.Part(text=question)])]

    # Agentic loop — Gemini calls tools until it has enough data
    while True:
        response = client.models.generate_content(
            model=GEMINI_MODEL,
            contents=contents,
            config=types.GenerateContentConfig(
                tools=[TOOLS_DEF],
                system_instruction=SYSTEM_PROMPT,
                temperature=0.2,
                max_output_tokens=2048
            )
        )

        contents.append(response.candidates[0].content)

        fc_parts = [p for p in response.candidates[0].content.parts if p.function_call]

        if not fc_parts:
            answer = response.text or "I could not generate a response."
            return jsonify({"answer": answer, "tools_used": tools_used})

        tool_result_parts = []
        for part in fc_parts:
            fc = part.function_call
            tools_used.append(fc.name)
            result = execute_tool(fc.name, dict(fc.args))
            tool_result_parts.append(
                types.Part(
                    function_response=types.FunctionResponse(
                        name=fc.name,
                        response={"result": result}
                    )
                )
            )

        contents.append(types.Content(role="user", parts=tool_result_parts))


if __name__ == "__main__":
    app.run(debug=True)
