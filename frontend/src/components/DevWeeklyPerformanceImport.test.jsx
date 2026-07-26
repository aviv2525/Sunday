import { describe, it, expect, vi, afterEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";

function makeFile(name = "weekly.csv", content = "a,b\n1,2", type = "text/csv") {
  return new File([content], name, { type });
}

// The dev-flag check runs once at module-evaluation time, so each test that
// needs a specific flag value stubs the env vars first, then re-imports a
// fresh copy of the module.
async function loadComponent() {
  vi.resetModules();
  const mod = await import("./DevWeeklyPerformanceImport");
  return mod.default;
}

const BASE_RESPONSE = {
  status: "completed",
  batch_id: "abc123",
  rows_received: 1,
  rows_processed: 1,
  rows_rejected: 0,
  duplicates_skipped: 0,
  employees_affected: 1,
  twins_updated: 1,
  chemistry_pairs_updated: 0,
  errors: [],
  affected_employee_ids: [101],
  twin_update_summary: [
    {
      employee_id: 101,
      before: {
        sales_readiness_score: 60, reliability_score: 60, customer_service_score: 60,
        overall_twin_score: 60, profile_confidence: 0.35,
      },
      after: {
        sales_readiness_score: 65, reliability_score: 60, customer_service_score: 60,
        overall_twin_score: 61, profile_confidence: 0.36,
      },
    },
  ],
};

describe("DevWeeklyPerformanceImport", () => {
  afterEach(() => {
    vi.unstubAllEnvs();
    vi.restoreAllMocks();
    vi.resetModules();
  });

  it("renders nothing when the dev flag is disabled", async () => {
    vi.stubEnv("DEV", false);
    vi.stubEnv("VITE_ENABLE_DEV_IMPORT", "false");
    const Component = await loadComponent();
    const { container } = render(<Component />);
    expect(container).toBeEmptyDOMElement();
  });

  it("keeps the upload button disabled until a file is selected", async () => {
    vi.stubEnv("DEV", true);
    const Component = await loadComponent();
    render(<Component />);

    expect(screen.getByText("Development: Weekly Performance Import")).toBeInTheDocument();
    expect(screen.getByText("DEV ONLY")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /upload and update digital twins/i })).toBeDisabled();
  });

  it("sends a POST with FormData field name 'file' and no manual Content-Type", async () => {
    vi.stubEnv("DEV", true);
    const fetchMock = vi.fn().mockResolvedValue({ ok: true, status: 200, json: async () => BASE_RESPONSE });
    globalThis.fetch = fetchMock;

    const Component = await loadComponent();
    render(<Component />);

    fireEvent.change(screen.getByLabelText(/csv file/i), { target: { files: [makeFile()] } });
    const button = screen.getByRole("button", { name: /upload and update digital twins/i });
    expect(button).toBeEnabled();

    fireEvent.click(button);
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));

    const [url, options] = fetchMock.mock.calls[0];
    expect(url).toBe("/weekly-performance/import");
    expect(options.method).toBe("POST");
    expect(options.body).toBeInstanceOf(FormData);
    expect(options.body.get("file").name).toBe("weekly.csv");
    expect(options.headers).toBeUndefined();
  });

  it("shows the loading state and disables the button while importing", async () => {
    vi.stubEnv("DEV", true);
    let resolveFetch;
    globalThis.fetch = vi.fn().mockReturnValue(new Promise((resolve) => { resolveFetch = resolve; }));

    const Component = await loadComponent();
    render(<Component />);
    fireEvent.change(screen.getByLabelText(/csv file/i), { target: { files: [makeFile()] } });
    const button = screen.getByRole("button", { name: /upload and update digital twins/i });
    fireEvent.click(button);

    expect(await screen.findByText(/importing weekly performance and updating digital twins/i)).toBeInTheDocument();
    expect(button).toBeDisabled();

    resolveFetch({ ok: true, status: 200, json: async () => BASE_RESPONSE });
    await waitFor(() =>
      expect(screen.queryByText(/importing weekly performance and updating digital twins/i)).not.toBeInTheDocument()
    );
  });

  it("shows the success result panel with the before/after comparison after a successful import", async () => {
    vi.stubEnv("DEV", true);
    globalThis.fetch = vi.fn().mockResolvedValue({ ok: true, status: 200, json: async () => BASE_RESPONSE });

    const Component = await loadComponent();
    render(<Component />);
    fireEvent.change(screen.getByLabelText(/csv file/i), { target: { files: [makeFile()] } });
    fireEvent.click(screen.getByRole("button", { name: /upload and update digital twins/i }));

    expect(await screen.findByText(/digital twin update completed successfully/i)).toBeInTheDocument();
    expect(screen.getByText("101")).toBeInTheDocument();
    expect(screen.getByText("completed")).toBeInTheDocument();
  });

  it("shows validation errors in an expandable 'View validation errors' section", async () => {
    vi.stubEnv("DEV", true);
    globalThis.fetch = vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => ({
        ...BASE_RESPONSE,
        rows_processed: 1,
        rows_rejected: 1,
        errors: [{ row: 3, errors: ["hours_worked must be numeric"] }],
      }),
    });

    const Component = await loadComponent();
    render(<Component />);
    fireEvent.change(screen.getByLabelText(/csv file/i), { target: { files: [makeFile()] } });
    fireEvent.click(screen.getByRole("button", { name: /upload and update digital twins/i }));

    const summary = await screen.findByText(/view validation errors/i);
    expect(summary).toBeInTheDocument();
    // Row-level errors render "Row N", not raw JSON.
    expect(screen.getByText(/hours_worked must be numeric/i)).toBeInTheDocument();
    expect(screen.getByText(/Row 3/)).toBeInTheDocument();
  });

  it("shows a warning when the import succeeds but zero twins were updated", async () => {
    vi.stubEnv("DEV", true);
    globalThis.fetch = vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => ({
        ...BASE_RESPONSE,
        rows_processed: 0,
        rows_rejected: 1,
        twins_updated: 0,
        affected_employee_ids: [],
        twin_update_summary: [],
        errors: [{ employee_id: 999999, errors: ["unknown employee_id 999999"] }],
      }),
    });

    const Component = await loadComponent();
    render(<Component />);
    fireEvent.change(screen.getByLabelText(/csv file/i), { target: { files: [makeFile()] } });
    fireEvent.click(screen.getByRole("button", { name: /upload and update digital twins/i }));

    expect(await screen.findByText(/no digital twins were updated/i)).toBeInTheDocument();
    // The "completed successfully" verification message must NOT show when nothing was updated.
    expect(screen.queryByText(/digital twin update completed successfully/i)).not.toBeInTheDocument();
  });
});
