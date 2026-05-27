import os
import time
import faiss
import numpy as np
import pandas as pd

from google import genai
from google.genai import types
from huggingface_hub import InferenceClient


# ==========================================================
# HARD-CODED TOKENS
# ==========================================================

GEMINI_API_KEY = "PUT_YOUR_GEMINI_API_KEY_HERE"
HF_TOKEN = "PUT_YOUR_HUGGING_FACE_TOKEN_HERE"


# ==========================================================
# CONFIGURATION
# ==========================================================

UPLOADS_FOLDER = "uploads"

HF_EMBEDDING_MODEL = "ibm-granite/granite-embedding-97m-multilingual-r2"
GEMINI_MODEL = "gemini-2.5-flash"

TOP_K = 5
BATCH_SIZE = 1


# ==========================================================
# CLIENTS
# ==========================================================

gemini_client = genai.Client(api_key=GEMINI_API_KEY)

hf_client = InferenceClient(
    provider="hf-inference",
    api_key=HF_TOKEN
)


# ==========================================================
# CSV → TEXT CHUNKS
# Each CSV row becomes one readable text chunk for the RAG.
# ==========================================================

def employees_row_to_text(row):
    return (
        f"Employee: {row['name']} (ID: {row['employee_id']}) | "
        f"Role: {row['role']} | "
        f"Phone: {row['phone']} | "
        f"Hired: {row['hire_date']}"
    )


def products_row_to_text(row):
    margin = row['sale_price'] - row['cost_price']
    margin_pct = round(margin / row['sale_price'] * 100, 1)
    return (
        f"Product: {row['product_name']} (ID: {row['product_id']}) | "
        f"Category: {row['category']} | "
        f"Cost Price: {row['cost_price']} NIS | "
        f"Sale Price: {row['sale_price']} NIS | "
        f"Profit Margin: {margin} NIS ({margin_pct}%)"
    )


def schedule_row_to_text(row):
    return (
        f"Work Schedule: {row['employee_name']} works on {row['day']} "
        f"(week {row['week']}) | "
        f"Shift: {row['shift_start']} to {row['shift_end']}"
    )


def shift_request_row_to_text(row):
    return (
        f"Shift Request from {row['employee_name']} (ID: {row['employee_id']}) | "
        f"Submitted: {row['submitted_date']} | "
        f"Type: {row['request_type']} on {row['requested_day']} | "
        f"Reason: {row['reason']} | "
        f"Status: {row['status']}"
    )


def sales_row_to_text(row):
    shortage_note = (
        f"CASH SHORTAGE of {abs(row['shortage'])} NIS"
        if row['shortage'] < 0
        else "No cash shortage"
    )
    return (
        f"Sales Record: {row['employee_name']} (ID: {row['employee_id']}) on {row['date']} | "
        f"Sales Amount: {row['sales_amount']} NIS | "
        f"Items Sold: {row['items_sold']} | "
        f"Opening Cash: {row['opening_cash']} NIS | "
        f"Closing Cash: {row['closing_cash']} NIS | "
        f"Expected: {row['expected_closing']} NIS | "
        f"{shortage_note}"
    )


# Maps each CSV filename to its row converter
ROW_CONVERTERS = {
    "employees.csv":       employees_row_to_text,
    "products.csv":        products_row_to_text,
    "work_schedule.csv":   schedule_row_to_text,
    "shift_requests.csv":  shift_request_row_to_text,
    "daily_sales_cash.csv": sales_row_to_text,
}


def load_csv_chunks(folder=UPLOADS_FOLDER):
    """
    Reads all known CSV files from the uploads folder.
    Converts each row to a text chunk using the row converters above.
    Returns a flat list of text strings.
    """
    if not os.path.exists(folder):
        raise FileNotFoundError(
            f"Folder '{folder}' not found. "
            "Make sure you are running from the project root."
        )

    chunks = []

    for filename, converter in ROW_CONVERTERS.items():
        path = os.path.join(folder, filename)

        if not os.path.exists(path):
            print(f"  [skip] {filename} not found.")
            continue

        df = pd.read_csv(path)

        if df.empty:
            print(f"  [skip] {filename} is empty.")
            continue

        for _, row in df.iterrows():
            chunk = converter(row)
            chunks.append(chunk)

        print(f"  [ok]   {filename} → {len(df)} chunks")

    if not chunks:
        raise ValueError("No data found. Upload CSV files into the 'uploads/' folder.")

    return chunks


# ==========================================================
# PANDAS ANALYTICS → SUMMARY CHUNKS
# Computed aggregations become extra chunks in the RAG index.
# This lets the model answer questions like "who sold the most?"
# ==========================================================

def generate_analytics_chunks(folder=UPLOADS_FOLDER):
    """
    Uses Pandas to compute summaries and adds them as extra text chunks.
    These cover questions that need aggregation, not just row lookups.
    """
    chunks = []

    # ── Sales performance per employee ──────────────────────────
    sales_path = os.path.join(folder, "daily_sales_cash.csv")
    if os.path.exists(sales_path):
        df = pd.read_csv(sales_path)

        summary = (
            df.groupby("employee_name")
            .agg(
                total_sales=("sales_amount", "sum"),
                total_items=("items_sold", "sum"),
                shifts=("date", "count"),
                total_shortage=("shortage", "sum"),
            )
            .reset_index()
        )

        summary["avg_per_shift"] = (summary["total_sales"] / summary["shifts"]).round(0)
        summary = summary.sort_values("total_sales", ascending=False)

        for _, row in summary.iterrows():
            chunks.append(
                f"Sales Summary for {row['employee_name']}: "
                f"Total sales {row['total_sales']} NIS over {row['shifts']} shifts | "
                f"Average per shift: {row['avg_per_shift']} NIS | "
                f"Total items sold: {row['total_items']} | "
                f"Cash shortage total: {row['total_shortage']} NIS"
            )

        # Top performer
        top = summary.iloc[0]
        chunks.append(
            f"Best sales performer: {top['employee_name']} "
            f"with {top['total_sales']} NIS in total sales "
            f"({top['avg_per_shift']} NIS average per shift)."
        )

        # Cash shortage incidents
        shortages = df[df["shortage"] < 0]
        if not shortages.empty:
            names = ", ".join(shortages["employee_name"].unique())
            chunks.append(
                f"Cash shortage incidents this period: {len(shortages)} occurrences. "
                f"Employees involved: {names}. "
                f"Total missing cash: {shortages['shortage'].sum()} NIS."
            )
        else:
            chunks.append("Cash shortage report: No cash shortages recorded this period.")

    # ── Product category profitability ───────────────────────────
    products_path = os.path.join(folder, "products.csv")
    if os.path.exists(products_path):
        df = pd.read_csv(products_path)
        df["margin"] = df["sale_price"] - df["cost_price"]
        df["margin_pct"] = (df["margin"] / df["sale_price"] * 100).round(1)

        by_category = (
            df.groupby("category")
            .agg(
                product_count=("product_id", "count"),
                avg_margin_nis=("margin", "mean"),
                avg_margin_pct=("margin_pct", "mean"),
            )
            .reset_index()
            .sort_values("avg_margin_nis", ascending=False)
        )

        for _, row in by_category.iterrows():
            chunks.append(
                f"Product Category '{row['category']}': "
                f"{row['product_count']} products | "
                f"Average profit margin: {row['avg_margin_nis']:.0f} NIS "
                f"({row['avg_margin_pct']:.1f}%)"
            )

        most_profitable = by_category.iloc[0]
        chunks.append(
            f"Most profitable product category: {most_profitable['category']} "
            f"with an average margin of {most_profitable['avg_margin_nis']:.0f} NIS "
            f"({most_profitable['avg_margin_pct']:.1f}%)."
        )

    # ── Shift requests by status ─────────────────────────────────
    requests_path = os.path.join(folder, "shift_requests.csv")
    if os.path.exists(requests_path):
        df = pd.read_csv(requests_path)

        for status, group in df.groupby("status"):
            names = ", ".join(group["employee_name"].tolist())
            chunks.append(
                f"Shift requests with status '{status}': "
                f"{len(group)} request(s) — {names}."
            )

    # ── Schedule coverage per day ─────────────────────────────────
    schedule_path = os.path.join(folder, "work_schedule.csv")
    if os.path.exists(schedule_path):
        df = pd.read_csv(schedule_path)
        coverage = df.groupby("day")["employee_name"].apply(list).reset_index()

        for _, row in coverage.iterrows():
            names = ", ".join(row["employee_name"])
            chunks.append(
                f"Employees scheduled on {row['day']}: "
                f"{len(row['employee_name'])} people — {names}."
            )

    print(f"  [analytics] Generated {len(chunks)} Pandas summary chunks.")
    return chunks


# ==========================================================
# HUGGING FACE CLOUD EMBEDDINGS
# ==========================================================

def normalize_embedding_output(raw_output, expected_count):
    arr = np.array(raw_output, dtype="float32")

    if arr.ndim == 1:
        arr = arr.reshape(1, -1)
    elif arr.ndim == 2:
        if arr.shape[0] != expected_count and expected_count == 1:
            arr = arr.mean(axis=0, keepdims=True)
    elif arr.ndim == 3:
        arr = arr.mean(axis=1)
    else:
        raise ValueError(f"Unexpected embedding dimensions: {arr.ndim}")

    if arr.shape[0] != expected_count:
        raise ValueError(
            f"Embedding count mismatch. Expected {expected_count}, got {arr.shape[0]}"
        )

    return arr.astype("float32")


def hf_embed_with_retries(inputs, expected_count, max_retries=5):
    for attempt in range(1, max_retries + 1):
        try:
            result = hf_client.feature_extraction(inputs, model=HF_EMBEDDING_MODEL)
            return normalize_embedding_output(result, expected_count)
        except Exception as e:
            print(f"  HuggingFace embed failed (attempt {attempt}/{max_retries}): {e}")
            if attempt == max_retries:
                raise
            time.sleep(attempt * 3)


def embed_texts(texts, batch_size=BATCH_SIZE):
    all_embeddings = []
    total_batches = (len(texts) + batch_size - 1) // batch_size

    for i, start in enumerate(range(0, len(texts), batch_size), 1):
        batch = texts[start: start + batch_size]
        print(f"  Embedding batch {i}/{total_batches}...")
        embeddings = hf_embed_with_retries(batch, expected_count=len(batch))
        all_embeddings.append(embeddings)

    result = np.vstack(all_embeddings).astype("float32")
    print(f"  Embeddings ready. Shape: {result.shape}")
    return result


def embed_query(query):
    return hf_embed_with_retries(query, expected_count=1).astype("float32")


# ==========================================================
# FAISS VECTOR SEARCH
# ==========================================================

def build_faiss_index(embeddings):
    faiss.normalize_L2(embeddings)
    index = faiss.IndexFlatIP(embeddings.shape[1])
    index.add(embeddings)
    print(f"  FAISS index built with {index.ntotal} vectors.")
    return index


def retrieve(query, index, chunks, k=TOP_K):
    query_vec = embed_query(query)
    faiss.normalize_L2(query_vec)

    scores, indexes = index.search(query_vec, k)

    retrieved = [chunks[i] for i in indexes[0] if i != -1]

    print("\n--- Retrieved Chunks ---")
    for i, chunk in enumerate(retrieved, 1):
        print(f"  [{i}] {chunk}")
    print("------------------------")

    return retrieved


# ==========================================================
# GEMINI LLM
# ==========================================================

def ask_gemini(context, question):
    prompt = f"""You are SalesInsight AI, a business analytics assistant for a retail clothing store.

Use the provided data context to answer the manager's question accurately and concisely.

Rules:
1. Answer using only the provided context.
2. If the context is insufficient, say: "I don't have enough data, but based on what I can see..."
3. When mentioning money, use NIS (₪).
4. Be specific — include employee names and numbers when relevant.
5. Do not invent facts.

Data Context:
{context}

Manager's Question:
{question}

Answer:"""

    response = gemini_client.models.generate_content(
        model=GEMINI_MODEL,
        contents=prompt,
        config=types.GenerateContentConfig(
            temperature=0.2,
            max_output_tokens=600,
            thinking_config=types.ThinkingConfig(thinking_budget=0)
        )
    )

    return response.text.strip()


# ==========================================================
# MAIN
# ==========================================================

def main():
    print("=" * 55)
    print("  SalesInsight AI — RAG Demo")
    print("  Embeddings: HuggingFace  |  LLM: Gemini  |  Search: FAISS")
    print("=" * 55)

    print("\n[1] Loading CSV data chunks...")
    row_chunks = load_csv_chunks(UPLOADS_FOLDER)

    print("\n[2] Generating Pandas analytics chunks...")
    analytics_chunks = generate_analytics_chunks(UPLOADS_FOLDER)

    all_chunks = row_chunks + analytics_chunks
    print(f"\n  Total chunks in index: {len(all_chunks)}")

    print("\n[3] Embedding all chunks with HuggingFace...")
    embeddings = embed_texts(all_chunks)

    print("\n[4] Building FAISS index...")
    index = build_faiss_index(embeddings)

    print("\nRAG system ready. Type 'exit' to quit.\n")

    while True:
        question = input("Ask something: ").strip()

        if question.lower() == "exit":
            print("Goodbye.")
            break

        if not question:
            continue

        top_chunks = retrieve(question, index, all_chunks, k=TOP_K)
        context = "\n".join(top_chunks)

        answer = ask_gemini(context, question)

        print(f"\nAnswer:\n{answer}\n")


if __name__ == "__main__":
    main()
