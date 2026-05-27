# SalesInsight AI

An AI-powered business analytics assistant for retail store managers.  
Ask questions in natural language and get data-driven answers based on your store's CSV data.

## What it does

- Upload CSVs for employees, schedules, shift requests, products, and daily sales
- Ask free-form questions: *"Who should I schedule on Wednesday?"*, *"Was there a cash shortage this week?"*
- AI uses **tool calling** to fetch the relevant data from your CSVs in real time
- Displays which tools were invoked for each answer (RAG transparency)
- Add new employees directly from the UI

## Tech Stack

| Component | Technology |
|-----------|-----------|
| Web Framework | Flask (Python) |
| AI Model | Gemini 2.5 Flash (Google) |
| Tools / Function Calling | Google GenAI SDK |
| Embeddings (RAG demo) | HuggingFace — IBM Granite |
| Vector Search (RAG demo) | FAISS |
| Data Processing | Pandas |
| Containerization | Docker / docker-compose |

## Project Structure

```
salesinsight-ai/
├── app.py                  # Flask app + Gemini tool use logic
├── rag_example.py          # Standalone RAG demo (HuggingFace + FAISS + Gemini)
├── templates/index.html    # Frontend UI
├── static/style.css        # Styles
├── uploads/                # CSV data files (sample data included)
│   ├── employees.csv
│   ├── products.csv
│   ├── work_schedule.csv
│   ├── shift_requests.csv
│   └── daily_sales_cash.csv
├── .env.example            # API key template
├── requirements.txt
├── Dockerfile
└── docker-compose.yml
```

## How to Run

### Option 1 — Python (local)

```bash
# 1. Clone the repository
git clone <your-repo-url>
cd salesinsight-ai

# 2. Install dependencies
pip install -r requirements.txt

# 3. Set your API keys
cp .env.example .env
# Edit .env and fill in your GEMINI_API_KEY and HF_TOKEN

# 4. Run
python app.py
```

Open `http://localhost:5000`

### Option 2 — Docker

```bash
# 1. Set your API keys
cp .env.example .env
# Edit .env and fill in your GEMINI_API_KEY and HF_TOKEN

# 2. Build and run
docker-compose up --build
```

Open `http://localhost:5000`

## How it works

1. User types a question in the browser
2. Flask sends the question to Gemini with 5 tool definitions
3. Gemini decides which tool(s) to call (e.g. `get_work_schedule`, `get_daily_sales`)
4. Flask executes the tools — reads the relevant CSV with Pandas and returns the data
5. Gemini analyzes the data and writes a natural language answer
6. The UI displays the answer and shows which tools were used

## RAG Demo (rag_example.py)

A standalone script demonstrating the full RAG pipeline:
- Loads all CSVs and converts each row to a text chunk
- Generates Pandas analytics summaries as additional chunks
- Embeds everything with HuggingFace (IBM Granite)
- Stores vectors in a FAISS index
- Answers questions by retrieving relevant chunks and sending them to Gemini

```bash
python rag_example.py
```

## Example Questions

- Who should I schedule on Wednesday?
- Was there any cash shortage this week?
- Who had the best sales performance?
- Which employees have pending shift requests?
- What is our most profitable product category?

## API Keys

| Key | Where to get |
|-----|-------------|
| `GEMINI_API_KEY` | [Google AI Studio](https://aistudio.google.com/) |
| `HF_TOKEN` | [HuggingFace Settings](https://huggingface.co/settings/tokens) |
