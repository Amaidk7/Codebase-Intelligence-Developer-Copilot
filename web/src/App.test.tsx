// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import App from "./App";

const SHA = "a".repeat(40);

function jsonResponse(body: unknown, status = 200) {
  return Promise.resolve(new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } }));
}

const calls: { url: string; method: string; key: string | null }[] = [];

beforeEach(() => {
  sessionStorage.clear();
  calls.length = 0;
  vi.stubGlobal("fetch", (url: string, init: RequestInit = {}) => {
    const headers = (init.headers ?? {}) as Record<string, string>;
    calls.push({ url, method: init.method ?? "GET", key: headers["X-API-Key"] ?? null });
    const path = url.replace("http://127.0.0.1:8000", "");
    if (path === "/v1/repos") {
      return jsonResponse([{ id: 1, remote_url: "https://github.com/psf/requests", default_branch: "main", created_at: "x" }]);
    }
    if (path === "/v1/repos/1/commits") {
      return jsonResponse([{ commit_sha: SHA, status: "ready", indexed_at: null, embedding_model: "m" }]);
    }
    if (path === "/v1/chat") {
      return jsonResponse({
        answer: "Defined in [a.py:L2-L3].", citations: [{ path: "a.py", start_line: 2, end_line: 3, chunk_id: 5 }],
        trace_id: 1, intent: "qa", commit_sha: SHA, citations_valid: true, abstained: false, latency_ms: 12,
      });
    }
    if (path === "/v1/chunks/5") {
      return jsonResponse({ id: 5, path: "a.py", symbol: "a.f", start_line: 1, end_line: 4, commit_sha: SHA, text: "l1\nl2\nl3\nl4" });
    }
    return jsonResponse({ detail: "not mocked" }, 404);
  });
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it("asks a question, shows a verified citation and opens the cited code with highlighted lines", async () => {
  render(<App />);
  fireEvent.change(screen.getByPlaceholderText("cp_..."), { target: { value: "cp_testkey" } });
  fireEvent.click(screen.getByRole("button", { name: "Continue" }));

  const textarea = await screen.findByPlaceholderText(/Ask about this repository/);
  await waitFor(() => expect(screen.getByRole("option", { name: SHA.slice(0, 12) })).toBeTruthy());

  fireEvent.change(textarea, { target: { value: "Where is f defined?" } });
  fireEvent.click(screen.getByRole("button", { name: "Ask" }));

  expect(await screen.findByText("citations verified")).toBeTruthy();
  fireEvent.click(await screen.findByRole("button", { name: "[a.py:L2-L3]" }));

  expect(await screen.findByText("a.py")).toBeTruthy();
  await waitFor(() => expect(document.querySelectorAll(".line.hot").length).toBe(2));
  expect(calls.every((c) => c.key === "cp_testkey")).toBe(true);
  expect(calls.some((c) => c.url.endsWith("/v1/chunks/5"))).toBe(true);
});

it("explains a 401 instead of failing silently", async () => {
  vi.stubGlobal("fetch", () => jsonResponse({ detail: "Invalid API key" }, 401));
  render(<App />);
  fireEvent.change(screen.getByPlaceholderText("cp_..."), { target: { value: "wrong" } });
  fireEvent.click(screen.getByRole("button", { name: "Continue" }));
  expect(await screen.findByText("Invalid or missing API key.")).toBeTruthy();
});