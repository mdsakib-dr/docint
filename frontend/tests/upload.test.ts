import { describe, expect, it } from "vitest";
import { precheckFile } from "@/lib/upload";

describe("precheckFile", () => {
  it("accepts supported non-empty files within the size limit", () => {
    expect(precheckFile({ name: "invoice.PDF", size: 1024 }, 200)).toBeNull();
    expect(precheckFile({ name: "register.csv", size: 10 }, 200)).toBeNull();
    expect(precheckFile({ name: "scan.tiff", size: 10 }, 200)).toBeNull();
  });

  it("rejects unsupported extensions", () => {
    expect(precheckFile({ name: "notes.txt", size: 10 }, 200)).toMatch(/Unsupported extension/);
    expect(precheckFile({ name: "noextension", size: 10 }, 200)).toMatch(/Unsupported extension/);
  });

  it("rejects empty and oversize files", () => {
    expect(precheckFile({ name: "empty.pdf", size: 0 }, 200)).toBe("File is empty");
    expect(precheckFile({ name: "big.pdf", size: 201 * 1024 * 1024 }, 200)).toMatch(/Larger than 200 MB/);
  });
});
