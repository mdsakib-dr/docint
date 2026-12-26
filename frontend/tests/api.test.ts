import { afterEach, describe, expect, it, vi } from "vitest";
import { API_BASE, api } from "@/lib/api";

function jsonResponse(status: number, body: unknown, statusText = "OK") {
  return {
    status,
    ok: status >= 200 && status < 300,
    statusText,
    json: async () => body,
  } as Response;
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("api client", () => {
  it("serializes document list filters and pagination", async () => {
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse(200, { items: [], total: 0 }));
    vi.stubGlobal("fetch", fetchMock);

    await api.listDocuments({ status: "failed", kind: "pdf", limit: 25, offset: 50, batch_id: undefined });

    const [url] = fetchMock.mock.calls[0];
    expect(url).toBe(`${API_BASE}/documents?status=failed&kind=pdf&limit=25&offset=50`);
  });

  it("omits empty search values", async () => {
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse(200, { items: [], total: 0, mode: "hybrid" }));
    vi.stubGlobal("fetch", fetchMock);

    await api.search({ q: "acme", mode: "hybrid", supplier: "" });

    expect(fetchMock.mock.calls[0][0]).toBe(`${API_BASE}/search?q=acme&mode=hybrid`);
  });

  it("parses the API error envelope into ApiError", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(jsonResponse(422, {
      error: {
        code: "VALIDATION_ERROR",
        message: "Some fields are invalid.",
        details: { fields: { total: "Must be a decimal string" } },
      },
    }, "Unprocessable Entity")));

    await expect(api.getInvoice("abc")).rejects.toMatchObject({
      status: 422,
      code: "VALIDATION_ERROR",
      message: "Some fields are invalid.",
      details: { fields: { total: "Must be a decimal string" } },
    });
  });

  it("returns undefined for 204 responses", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(jsonResponse(204, null, "No Content")));
    await expect(api.deleteDocument("abc")).resolves.toBeUndefined();
  });

  it("attaches If-Match when correcting an invoice", async () => {
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse(200, { id: "abc" }));
    vi.stubGlobal("fetch", fetchMock);

    await api.patchInvoice("abc", 7, { total: "1.00" });

    expect(fetchMock).toHaveBeenCalledWith(`${API_BASE}/invoices/abc`, expect.objectContaining({
      method: "PATCH",
      headers: expect.objectContaining({ "If-Match": "7" }),
      body: JSON.stringify({ total: "1.00" }),
    }));
  });
});
