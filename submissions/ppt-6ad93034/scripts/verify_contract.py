#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Contract keeper for Harbor Skill-Authoring tasks (BUCT P2 / 2026-12 跨赛道赛题).

The evaluator runs a Skill inside a container where:
  * original input lives at /input/case.json and /input/task.md (+ material files)
  * work happens under /app/work
  * final artifacts go to /app/output, including /app/output/result.json

The platform does not publish one fixed result schema for every case; the case's own
``output_contract`` is authoritative.  This module therefore:

  1. reads the case JSON and finds ``case_id`` and ``output_contract``;
  2. writes a result.json that keeps the contract verbatim, copies any contract field
     that can be matched to a computed result, and emits every unmapped field as null
     while listing it honestly (never invents values);
  3. validates the result before delivery (case_id, status, contract coverage,
     artifact existence, secret scan).

CLI
---
python verify_contract.py --case /input/case.json --result /app/output/result.json --out-dir /app/output
python verify_contract.py --print-fields --case /input/case.json
python verify_contract.py --self-test
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import tempfile
from datetime import datetime, timezone

VALID_STATUS = ("success", "partial", "insufficient_evidence", "failed")
BASE_KEYS = (
    "case_id",
    "status",
    "results",
    "sources",
    "uncertainty",
    "change_records",
    "output_contract",
    "contract_coverage",
    "artifacts",
)
_META_KEYS = {
    "type", "description", "required", "items", "properties", "schema", "status",
    "notes", "note", "version", "title", "fields", "field", "name", "dtype", "format",
    "unit", "units", "enum", "default", "example", "examples", "comment", "order",
    "label", "id", "key", "json_schema", "$schema", "additionalProperties",
}
_SECRET_RE = re.compile(
    r"(asp_[0-9a-fA-F]{4,}|hht_[0-9a-zA-Z]{10,}|sk-[0-9a-zA-Z]{16,}|"
    r"gh[pousr]_[A-Za-z0-9]{16,}|github_pat_[A-Za-z0-9_]{16,}|Bearer\s+[A-Za-z0-9._\-]{12,})"
)


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def read_json(path):
    with open(path, "r", encoding="utf-8-sig") as f:
        return json.load(f)


def write_json(path, obj):
    """Atomically write UTF-8 JSON so a timeout cannot leave a truncated result."""
    import uuid
    target = os.path.abspath(path)
    os.makedirs(os.path.dirname(target), exist_ok=True)
    temporary = target + ".tmp-" + uuid.uuid4().hex
    try:
        with open(temporary, "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False, indent=2, allow_nan=False)
            f.write("\n")
        os.replace(temporary, target)
    finally:
        if os.path.exists(temporary):
            os.remove(temporary)


def sha256_file(path, limit=None):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(1 << 20)
            if not chunk:
                break
            h.update(chunk)
            if limit and h.digest_size:
                pass
    return h.hexdigest()


def detect_case_id(case):
    if not isinstance(case, dict):
        return "unknown"
    for k in ("case_id", "caseId", "caseID", "id", "task_id", "taskId"):
        v = case.get(k)
        if isinstance(v, (str, int)) and str(v).strip():
            return str(v)
    for container in ("input", "meta", "metadata", "case"):
        sub = case.get(container)
        if isinstance(sub, dict):
            cid = detect_case_id(sub)
            if cid != "unknown":
                return cid
    return "unknown"


def find_contract(case):
    """Return the original output_contract object (dict/list) if present."""
    if not isinstance(case, dict):
        return None
    for k in ("output_contract", "outputContract", "contract"):
        if k in case and case[k] not in (None, "", {}, []):
            return case[k]
    for container in ("input", "task", "meta"):
        sub = case.get(container)
        if isinstance(sub, dict):
            c = find_contract(sub)
            if c is not None:
                return c
    return None


def _add_name(out, x):
    if isinstance(x, str):
        x = x.strip()
        if x and x not in out:
            out.append(x)


def _names_from_mapping(m):
    out = []
    if isinstance(m, dict):
        for k in m.keys():
            _add_name(out, k)
    elif isinstance(m, list):
        for it in m:
            if isinstance(it, str):
                _add_name(out, it)
            elif isinstance(it, dict):
                for kk in ("name", "field", "key", "id", "path"):
                    if isinstance(it.get(kk), str):
                        _add_name(out, it[kk])
                        break
    return out


def contract_fields(contract):
    """Best-effort extraction of expected output field names from output_contract."""
    if contract is None:
        return []
    if isinstance(contract, str):
        # A free-text contract: pull backticked / identifier-like names only minimally.
        return []
    if isinstance(contract, list):
        return _names_from_mapping(contract)
    if not isinstance(contract, dict):
        return []
    for key in ("fields", "required_fields", "output_fields", "outputs", "schema"):
        if key in contract:
            val = contract[key]
            if isinstance(val, dict):
                if "properties" in val and isinstance(val["properties"], dict):
                    return _names_from_mapping(val["properties"])
                sub = contract_fields(val)
                if sub:
                    return sub
                return _names_from_mapping(val)
            if isinstance(val, list):
                return _names_from_mapping(val)
    if "properties" in contract and isinstance(contract["properties"], dict):
        return _names_from_mapping(contract["properties"])
    out = []
    for k in contract.keys():
        if k in _META_KEYS:
            continue
        if not isinstance(k, str):
            continue
        if k.startswith("$"):
            continue
        out.append(k)
    return out


def _norm(s):
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", str(s).lower())


def _index_results(results):
    """Flatten results by normalized key for contract matching (one nesting level)."""
    idx = {}
    if isinstance(results, dict):
        for k, v in results.items():
            idx.setdefault(_norm(k), v)
        for k, v in results.items():
            if isinstance(v, dict):
                for k2, v2 in v.items():
                    idx.setdefault(_norm(k2), v2)
    return idx


def _index_contract(contract):
    """If the contract carries literal values (rare), return them by field name."""
    idx = {}
    if isinstance(contract, dict):
        for k, v in contract.items():
            if isinstance(v, dict) and k not in _META_KEYS:
                idx.setdefault(_norm(k), v)
    return idx


def build_result(case, status, results, sources=None, uncertainty=None,
                 change_records=None, artifacts=None, contract_overrides=None,
                 case_id=None, extra=None):
    """Assemble the canonical result dict (does not write it)."""
    if status not in VALID_STATUS:
        raise ValueError("status must be one of %s" % (VALID_STATUS,))
    case_id = case_id or detect_case_id(case)
    contract = find_contract(case)
    fields = contract_fields(contract)
    idx = _index_results(results)
    literal = _index_contract(contract)
    if isinstance(contract_overrides, dict):
        for k, v in contract_overrides.items():
            idx[_norm(k)] = v

    filled, unmapped = [], []
    top = {}
    for f in fields:
        nf = _norm(f)
        if nf in idx and idx[nf] is not None:
            top[f] = idx[nf]
            filled.append(f)
        elif nf in literal and isinstance(literal[nf], (str, int, float, bool)):
            top[f] = literal[nf]
            filled.append(f)
        else:
            # Preserve the contract's top-level shape without inventing a value.
            # null + fields_unmapped + uncertainty is explicit, machine-readable absence.
            top[f] = None
            unmapped.append(f)

    res = {
        "case_id": case_id,
        "status": status,
        "results": results if isinstance(results, dict) else {"value": results},
        "sources": sources or [],
        "uncertainty": uncertainty if isinstance(uncertainty, list) else ([uncertainty] if uncertainty else []),
        "change_records": change_records if isinstance(change_records, list) else ([change_records] if change_records else []),
        "output_contract": contract,
        "contract_coverage": {
            "contract_present": contract is not None,
            "fields_expected": fields,
            "fields_filled": filled,
            "fields_unmapped": unmapped,
            "note": "Unmapped fields are emitted as null and reported here; no value is fabricated.",
        },
        "artifacts": artifacts or [],
        "generated_at": now_iso(),
        "contract_keeper": "verify_contract.py",
    }
    for k, v in top.items():
        if k not in res:
            res[k] = v
    if isinstance(extra, dict):
        for k, v in extra.items():
            if k not in res:
                res[k] = v
    return res


def update_change_records(result, action, detail=None, path=None):
    if not isinstance(result.get("change_records"), list):
        result["change_records"] = []
    rec = {"time": now_iso(), "action": action}
    if detail:
        rec["detail"] = detail
    if path:
        rec["path"] = path
    result["change_records"].append(rec)
    return result


def scan_secrets(obj):
    """Return list of JSON pointer-ish paths whose string value looks like a secret."""
    hits = []

    def walk(x, path):
        if isinstance(x, str):
            m = _SECRET_RE.search(x)
            if m:
                hits.append({"path": path, "pattern": m.group(1)[:12] + "..."})
        elif isinstance(x, dict):
            for k, v in x.items():
                walk(v, path + "/" + str(k))
        elif isinstance(x, list):
            for i, v in enumerate(x):
                walk(v, path + "/" + str(i))

    walk(obj, "")
    return hits


def verify_result(case_path, result_path, out_dir=None):
    errors, warnings = [], []
    case = read_json(case_path) if case_path else None
    result = read_json(result_path)

    # 1. shape
    for k in ("case_id", "status", "results", "sources", "uncertainty", "change_records"):
        if k not in result:
            errors.append("missing base key: %s" % k)
    if result.get("status") not in VALID_STATUS:
        errors.append("invalid status: %r" % (result.get("status"),))

    # 2. case id
    if case is not None:
        want = detect_case_id(case)
        if want != "unknown" and str(result.get("case_id")) != want:
            errors.append("case_id mismatch: result=%r case=%r" % (result.get("case_id"), want))

    # 3. contract preserved + covered
    if case is not None:
        contract = find_contract(case)
        if contract is not None:
            if result.get("output_contract") != contract:
                errors.append("output_contract was not preserved verbatim")
            fields = contract_fields(contract)
            cov = result.get("contract_coverage") or {}
            unmapped = set(cov.get("fields_unmapped") or [])
            for f in fields:
                if f not in result:
                    errors.append("contract field missing from result top level: %s" % f)
            if unmapped:
                warnings.append("unmapped contract fields: %s" % ", ".join(sorted(unmapped)))
                if result.get("status") == "success":
                    errors.append("status=success is invalid while contract fields remain unmapped: %s" %
                                  ", ".join(sorted(unmapped)))

    # 4. artifacts exist inside out_dir
    if out_dir:
        out_abs = os.path.abspath(out_dir)
        for a in result.get("artifacts") or []:
            rel = a.get("path") if isinstance(a, dict) else a
            if not rel:
                continue
            full = os.path.abspath(os.path.join(out_abs, rel))
            if not (full == out_abs or full.startswith(out_abs + os.sep)):
                errors.append("artifact outside output dir: %s" % rel)
                continue
            if not os.path.exists(full):
                errors.append("artifact missing: %s" % rel)

    # 5. secrets
    for h in scan_secrets(result):
        errors.append("possible secret in result at %s (%s)" % (h["path"], h["pattern"]))

    return {"ok": not errors, "errors": errors, "warnings": warnings}


def selftest_dir(prefix="vk_"):
    """Writable scratch dir: env override -> cwd/.selftest_tmp -> system temp.

    Uses os.makedirs (not mkdtemp) so directory ACLs stay inherited and writable
    under restricted sandboxes.
    """
    import uuid
    base = os.environ.get("SKILL_SELFTEST_TMP")
    if not base:
        base = os.path.join(os.getcwd(), ".selftest_tmp")
    name = "%s%s" % (prefix, uuid.uuid4().hex[:8])
    try:
        d = os.path.join(base, name)
        os.makedirs(d, exist_ok=False)
        return d
    except Exception:
        d = os.path.join(tempfile.gettempdir(), name)
        os.makedirs(d, exist_ok=True)
        return d


def _self_test():
    tmp = selftest_dir("vk_selftest_")
    case = {
        "case_id": "demo-case-001",
        "output_contract": {
            "fields": {
                "summary": {"type": "string", "description": "one paragraph"},
                "row_count": {"type": "integer"},
                "missing_metric": {"type": "string"},
            }
        },
    }
    case_path = os.path.join(tmp, "case.json")
    write_json(case_path, case)
    res = build_result(
        case,
        "partial",
        {"summary": "demo", "row_count": 42, "missing_metric": None},
        sources=[{"file": "case.json", "locator": "/input/case.json"}],
        uncertainty=[],
    )
    # summary/row_count should be mapped; missing_metric remains a present, explicit null
    assert res["summary"] == "demo", res
    assert res["row_count"] == 42, res
    assert "missing_metric" in res and res["missing_metric"] is None, res
    cov = res["contract_coverage"]
    assert cov["fields_unmapped"] == ["missing_metric"], cov
    out_dir = os.path.join(tmp, "out")
    os.makedirs(out_dir, exist_ok=True)
    res_path = os.path.join(out_dir, "result.json")
    write_json(res_path, res)
    report = verify_result(case_path, res_path, out_dir=out_dir)
    assert report["ok"], report
    # A completed success may not carry an unmapped/null required field.
    success_with_gap = json.loads(json.dumps(res))
    success_with_gap["status"] = "success"
    write_json(res_path, success_with_gap)
    gap_report = verify_result(case_path, res_path, out_dir=out_dir)
    assert not gap_report["ok"] and any("status=success" in e for e in gap_report["errors"]), gap_report
    write_json(res_path, res)
    # secret detection
    res2 = json.loads(json.dumps(res))
    res2["results"]["oops"] = "token " + "asp_" + "1234abcd"
    res2["results"]["gh"] = "ghp_" + ("A" * 24)
    write_json(res_path, res2)
    report2 = verify_result(case_path, res_path, out_dir=out_dir)
    assert not report2["ok"], report2
    print("SELF-TEST PASSED:", tmp)
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="Contract keeper for Harbor Skill-Authoring result.json")
    ap.add_argument("--case", help="path to case.json")
    ap.add_argument("--result", help="path to result.json")
    ap.add_argument("--out-dir", help="output directory that artifact paths are relative to")
    ap.add_argument("--print-fields", action="store_true", help="print contract fields inferred from case.json")
    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args(argv)

    if args.self_test:
        return _self_test()
    if args.print_fields:
        case = read_json(args.case)
        print(json.dumps({"case_id": detect_case_id(case), "output_contract": find_contract(case),
                          "fields": contract_fields(find_contract(case))}, ensure_ascii=False, indent=2))
        return 0
    if not args.result:
        ap.error("--result is required (or use --self-test / --print-fields)")
    report = verify_result(args.case, args.result, args.out_dir)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
