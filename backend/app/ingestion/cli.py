"""Try the ingestion pipeline on real files:

    python -m app.ingestion.cli file1.pdf scan.png sheet.xlsx [--json] [--text]
"""
from __future__ import annotations

import argparse
import json
import sys
import time

from app.ingestion import IngestionError, ingest_file


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Run document ingestion on files")
    ap.add_argument("files", nargs="+")
    ap.add_argument("--json", action="store_true", help="machine-readable output")
    ap.add_argument("--text", action="store_true", help="print extracted text of every page")
    args = ap.parse_args(argv)

    failures = 0
    for f in args.files:
        t0 = time.perf_counter()
        try:
            res = ingest_file(f)
            out = {"file": f, "ok": True, "kind": res.kind, "seconds": round(time.perf_counter() - t0, 2),
                   "stats": res.stats, "warnings": res.warnings,
                   "page_warnings": {p.page_no: p.warnings for p in res.pages if p.warnings}}
        except IngestionError as e:
            failures += 1
            out = {"file": f, "ok": False, "error_code": e.code, "error": e.message,
                   "seconds": round(time.perf_counter() - t0, 2)}
        if args.json:
            print(json.dumps(out))
        else:
            status = "OK  " if out["ok"] else "FAIL"
            detail = out.get("stats") or {"error": f"{out['error_code']}: {out['error']}"}
            print(f"[{status}] {f} ({out['seconds']}s) {detail}")
            for pn, w in out.get("page_warnings", {}).items():
                print(f"        page {pn}: {w}")
        if args.text and out["ok"]:
            for p in res.pages:
                print(f"--- page {p.page_no} [{p.method}] {p.label or ''}\n{p.text}\n")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
