import { afterEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { api, Finding } from "@/lib/api";
import { FindingsPanel } from "@/components/invoice";
import { makeInvoice } from "./fixtures";

afterEach(() => {
  vi.restoreAllMocks();
});

const errorFinding: Finding = {
  id: 1, rule: "MISSING_TOTAL", field: "total", severity: "error",
  message: "Total is required.", context: {}, acknowledged_at: null, note: null,
};

const warningFinding: Finding = {
  id: 2, rule: "LOW_CONFIDENCE_FIELD", field: "supplier_name", severity: "warning",
  message: "Low confidence supplier.", context: { confidence: 0.4 },
  acknowledged_at: null, note: null,
};

describe("FindingsPanel", () => {
  it("disables approval while error findings remain", () => {
    render(<FindingsPanel invoice={makeInvoice({ findings: [errorFinding] })} onChanged={vi.fn()} />);
    expect(screen.getByRole("button", { name: "Approve" })).toBeDisabled();
    expect(screen.getByText(/fix 1 error finding/)).toBeInTheDocument();
  });

  it("acknowledges a warning with a note and refreshes the invoice", async () => {
    const refreshed = makeInvoice({ findings: [{ ...warningFinding, acknowledged_at: "2024-03-16T00:00:00Z" }] });
    const acknowledge = vi.spyOn(api, "acknowledgeFinding").mockResolvedValue(warningFinding);
    const getInvoice = vi.spyOn(api, "getInvoice").mockResolvedValue(refreshed);
    const onChanged = vi.fn();

    render(<FindingsPanel invoice={makeInvoice({ findings: [warningFinding] })} onChanged={onChanged} />);
    fireEvent.click(screen.getByRole("button", { name: "Acknowledge" }));
    fireEvent.change(screen.getByPlaceholderText(/why is this acceptable/i), {
      target: { value: "Verified by phone" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() => expect(acknowledge).toHaveBeenCalledWith(
      "11111111-1111-1111-1111-111111111111", 2, "Verified by phone"));
    expect(getInvoice).toHaveBeenCalled();
    expect(onChanged).toHaveBeenCalledWith(refreshed);
  });

  it("approves an invoice with no error findings", async () => {
    const approved = makeInvoice({ review_status: "approved" });
    const approve = vi.spyOn(api, "approveInvoice").mockResolvedValue(approved);
    const onChanged = vi.fn();

    render(<FindingsPanel invoice={makeInvoice()} onChanged={onChanged} />);
    fireEvent.click(screen.getByRole("button", { name: "Approve" }));

    await waitFor(() => expect(approve).toHaveBeenCalled());
    expect(onChanged).toHaveBeenCalledWith(approved);
  });
});
