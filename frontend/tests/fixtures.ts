import type { Invoice } from "@/lib/api";

export function makeInvoice(overrides: Partial<Invoice> = {}): Invoice {
  return {
    id: "11111111-1111-1111-1111-111111111111",
    document_id: "22222222-2222-2222-2222-222222222222",
    document_type: "invoice",
    page_start: 1,
    page_end: 1,
    source_kind: "document",
    invoice_number: "INV-1",
    invoice_date: "2024-03-15",
    supplier_name: "Acme Trading Ltd",
    customer_name: "Globex Corporation",
    subtotal: "1000",
    tax: "100",
    total: "1100",
    currency: "USD",
    discount: null,
    shipping: null,
    fields: {
      total: {
        value: "1100",
        confidence: 0.9,
        page: 1,
        evidence: "Total: 1100.00 USD",
        evidence_ok: true,
        source: "llm",
      },
    },
    line_items: [
      {
        position: 1,
        description: "Widget",
        quantity: "10",
        unit_price: "100",
        amount: "1000",
        page_no: 1,
        evidence: "Widget 10 100 1000",
      },
    ],
    findings: [],
    review_status: "ok",
    min_confidence: 0.9,
    version: 1,
    extraction_model: "heuristic-v1",
    prompt_version: "extract_v1.md",
    ...overrides,
  };
}
