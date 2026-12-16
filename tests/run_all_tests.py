#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Run all local synthetic regression audits, Skill self-tests and package checks.

Usage:
  python tests/run_all_tests.py [--slides-python PATH]

All test inputs are synthetic. No network access, platform submission or official case data.
"""
import argparse
import importlib.util
import json
import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SUBS = os.path.join(ROOT, "submissions")
LOCAL_DSH_PYTHON = r"D:\dsh\resources\runtime\primary-runtime\dependencies\python\python.exe"


def choose_slides_python(explicit):
    if explicit:
        return os.path.abspath(explicit)
    if importlib.util.find_spec("pptx") is not None:
        return sys.executable
    if os.path.exists(LOCAL_DSH_PYTHON):
        return LOCAL_DSH_PYTHON
    raise RuntimeError("python-pptx is unavailable; install requirements-dev.txt or pass --slides-python")


def run_one(results, label, python_exe, script, tmp_root):
    env = os.environ.copy()
    env["SKILL_SELFTEST_TMP"] = tmp_root
    proc = subprocess.run([python_exe, "-B", script], cwd=ROOT, env=env,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                          encoding="utf-8", errors="replace", timeout=240)
    combined = (proc.stdout + "\n" + proc.stderr).strip()
    lines = [line for line in combined.splitlines() if line.strip()]
    results.append({"name": label, "exit": proc.returncode,
                    "tail": lines[-5:]})
    return proc.returncode == 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--slides-python", default=None)
    ap.add_argument("--json-out", default=None)
    args = ap.parse_args()
    slides_python = choose_slides_python(args.slides_python)
    tmp_root = os.path.join(ROOT, "tests", "selftest_tmp")
    os.makedirs(tmp_root, exist_ok=True)
    results = []
    jobs = [
        ("audit:data", sys.executable, "tests/audit_data_analysis.py"),
        ("audit:figures", sys.executable, "tests/audit_figtool.py"),
        ("audit:slides", slides_python, "tests/audit_slidetool.py"),
        ("audit:chart", sys.executable, "tests/audit_chartparse.py"),
        ("audit:formula", sys.executable, "tests/audit_formula_tool.py"),
        ("audit:contract", sys.executable, "tests/audit_contract.py"),
        ("selftest:data", sys.executable, "submissions/agent-6aefb2fd/scripts/analyze.py"),
        ("selftest:figures", sys.executable, "submissions/challenge-1bd90d8a/scripts/figtool.py"),
        ("selftest:slides", slides_python, "submissions/challenge-20870c35/scripts/slidetool.py"),
        ("selftest:chart", sys.executable, "submissions/challenge-f35e4ca5/scripts/chartparse.py"),
        ("selftest:formula", sys.executable, "submissions/challenge-7c37626c/scripts/formula_tool.py"),
        ("selftest:contract", sys.executable, "submissions/agent-6aefb2fd/scripts/verify_contract.py"),
        ("check:packages", sys.executable, "tests/validate_submissions.py"),
        ("check:doc-flags", sys.executable, "tests/check_doc_flags.py"),
    ]
    try:
        for label, py, script in jobs:
            if label.startswith("selftest:"):
                env = os.environ.copy(); env["SKILL_SELFTEST_TMP"] = tmp_root
                proc = subprocess.run([py, "-B", script, "--self-test"], cwd=ROOT, env=env,
                                      stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                      encoding="utf-8", errors="replace", timeout=240)
                combined = (proc.stdout + "\n" + proc.stderr).strip()
                results.append({"name": label, "exit": proc.returncode,
                                "tail": [x for x in combined.splitlines() if x.strip()][-5:]})
            else:
                run_one(results, label, py, script, tmp_root)
    finally:
        shutil.rmtree(tmp_root, ignore_errors=True)
    ok = all(r["exit"] == 0 for r in results)
    report = {"ok": ok, "synthetic_only": True, "n_checks": len(results),
              "slides_python": slides_python, "results": results}
    text = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8") as f:
            f.write(text)
    for r in results:
        print("%-20s %s" % (r["name"], "PASS" if r["exit"] == 0 else "FAIL(%s)" % r["exit"]))
        if r["exit"] != 0:
            for line in r["tail"]:
                print("  " + line)
    print("ALL %d CHECKS PASSED (synthetic/local only)" % len(results) if ok else "CHECKS FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
