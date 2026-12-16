#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Assemble / verify /app/output/result.json from a results bundle (shared helper).

Usage:
  python finalize_result.py --case /input/case.json --out /app/output \
      --bundle /app/work/results_bundle.json [--check-only]
  python finalize_result.py --case /input/case.json --out /app/output --init

``--init`` writes an honest partial result immediately after input inventory. Later,
``--bundle`` replaces it with the completed result. This guarantees a contract-shaped
artefact exists before expensive analysis starts.

bundle JSON (all keys optional except results):
{
  "status": "success|partial|insufficient_evidence|failed",
  "results": {...},
  "sources": [...],
  "uncertainty": [...],
  "change_records": [...],
  "artifacts": [... relative paths under /app/output ...],
  "overrides": { output_contract field name -> agent-authored value },
  "case_id": "optional explicit case id"
}
"""
from __future__ import annotations

import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import verify_contract as vk


def main(argv=None):
    ap = argparse.ArgumentParser(description="Finalize result.json from a bundle and verify it")
    ap.add_argument("--case", default="/input/case.json")
    ap.add_argument("--out", default="/app/output")
    ap.add_argument("--bundle", required=False)
    ap.add_argument("--init", action="store_true",
                    help="write an initial status=partial result before processing; no bundle needed")
    ap.add_argument("--check-only", action="store_true", help="only verify existing result.json")
    args = ap.parse_args(argv)
    if not args.check_only and not args.init and not args.bundle:
        ap.error("--bundle is required unless --init or --check-only is used")
    if args.init and args.bundle:
        ap.error("--init and --bundle are mutually exclusive")
    result_path = os.path.join(args.out, "result.json")
    if not args.check_only:
        case = vk.read_json(args.case) if os.path.exists(args.case) else {}
        if args.init:
            bundle = {
                "status": "partial",
                "results": {},
                "sources": [],
                "uncertainty": ["Processing has started but is not complete; contract fields not yet computed are null."],
                "change_records": [{"action": "initialize", "detail": "early contract-shaped fallback result"}],
                "artifacts": [],
            }
        else:
            bundle = vk.read_json(args.bundle)
        result = vk.build_result(
            case,
            bundle.get("status", "success"),
            bundle.get("results", {}),
            sources=bundle.get("sources", []),
            uncertainty=bundle.get("uncertainty", []),
            change_records=bundle.get("change_records", []),
            artifacts=bundle.get("artifacts", []),
            contract_overrides=bundle.get("overrides"),
            case_id=bundle.get("case_id"),
        )
        vk.write_json(result_path, result)
    report = vk.verify_result(args.case if os.path.exists(args.case) else None, result_path, args.out)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
