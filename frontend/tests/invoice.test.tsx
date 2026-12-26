import { afterEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { ApiError, api } from "@/lib/api";
import { FieldEditor, LineItemsEditor } from "@/components/invoice";
import { makeInvoice } from "./fixtures";

afterEach(() => {
  vi.restoreAllMocks();
});

describe("FieldEditor", () => {
  it("saves an inline correction with optimistic-locking version", async () => {
    const updated = makeInvoice({ version: 2, total: "1200" });
    const patch = vi.spyOn(api, "patchInvoice").mockResolvedValue(updated);
    const onSaved = vi.fn();

    render(<FieldEditor invoice={makeInvoice()} field="total" value="1100" onSaved={onSaved} />);
    fireEvent.click(screen.getByRole("button", { name: "Edit" }));
    fireEvent.change(screen.getByDisplayValue("1100"), { target: { value: "1200" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() => expect(patch).toHaveBeenCalledWith(
      "11111111-1111-1111-1111-111111111111", 1, { total: "1200" }));
    expect(onSaved).toHaveBeenCalledWith(updated);
  });

  it("rejects a non-decimal amount before calling the API", () => {
    const patch = vi.spyOn(api, "patchInvoice");

    render(<FieldEditor invoice={makeInvoice()} field="subtotal" value="1000" onSaved={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: "Edit" }));
    fireEvent.change(screen.getByDisplayValue("1000"), { target: { value: "1,000" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));

    expect(screen.getByText(/decimal string/)).toBeInTheDocument();
    expect(patch).not.toHaveBeenCalled();
  });

  it("offers reload/overwrite after a version conflict", async () => {
    const current = makeInvoice({ version: 3, total: "1300" });
    vi.spyOn(api, "patchInvoice").mockRejectedValue(
      new ApiError(412, "VERSION_CONFLICT", "changed", { current }));

    render(<FieldEditor invoice={makeInvoice()} field="total" value="1100" onSaved={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: "Edit" }));
    fireEvent.click(screen.getByRole("button", { name: "Save" }));

    expect(await screen.findByText("Someone else changed this invoice.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Reload" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Overwrite" })).toBeInTheDocument();
  });

  it("starts editing when the keyboard shortcut requests it", () => {
    render(<FieldEditor invoice={makeInvoice()} field="invoice_number" value="INV-1"
      onSaved={vi.fn()} autoEdit onAutoEdit={vi.fn()} />);
    expect(screen.getByDisplayValue("INV-1")).toBeInTheDocument();
  });
});

describe("LineItemsEditor", () => {
  it("replaces the line-item set via PATCH", async () => {
    const updated = makeInvoice();
    const patch = vi.spyOn(api, "patchInvoice").mockResolvedValue(updated);
    const onSaved = vi.fn();

    render(<LineItemsEditor invoice={makeInvoice()} onSaved={onSaved} />);
    fireEvent.click(screen.getByRole("button", { name: "Edit line items" }));
    fireEvent.change(screen.getByLabelText("Line 1 amount"), { target: { value: "1200" } });
    fireEvent.click(screen.getByRole("button", { name: "Save line items" }));

    await waitFor(() => expect(patch).toHaveBeenCalledWith(
      "11111111-1111-1111-1111-111111111111", 1, {
        line_items: [{ description: "Widget", quantity: "10", unit_price: "100", amount: "1200" }],
      }));
    expect(onSaved).toHaveBeenCalledWith(updated);
  });

  it("validates amounts before saving", () => {
    const patch = vi.spyOn(api, "patchInvoice");
    render(<LineItemsEditor invoice={makeInvoice()} onSaved={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: "Edit line items" }));
    fireEvent.change(screen.getByLabelText("Line 1 quantity"), { target: { value: "ten" } });
    fireEvent.click(screen.getByRole("button", { name: "Save line items" }));

    expect(screen.getByText(/must be a decimal string/)).toBeInTheDocument();
    expect(patch).not.toHaveBeenCalled();
  });

  it("can add and remove editable rows", () => {
    render(<LineItemsEditor invoice={makeInvoice()} onSaved={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: "Edit line items" }));
    fireEvent.click(screen.getByRole("button", { name: "Add line" }));
    expect(screen.getByLabelText("Line 2 description")).toHaveValue("");
    fireEvent.click(screen.getByRole("button", { name: "Remove line 2" }));
    expect(screen.queryByLabelText("Line 2 description")).not.toBeInTheDocument();
  });
});
