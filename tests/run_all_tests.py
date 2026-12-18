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
                    "head": lines[:12], "tail": lines[-120:]})
    return proc.returncode == 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--slides-python", default=None)
    ap.add_argument("--json-out", default=None)
    args = ap.parse_args()
    slides_python = choose_slides_python(args.slides_python)
    os.environ["BUCT_SLIDES_PYTHON"] = slides_python
    tmp_root = os.path.join(ROOT, "tests", "selftest_tmp")
    os.makedirs(tmp_root, exist_ok=True)
    results = []
    jobs = [
        ("audit:agent-data", sys.executable, "tests/audit_data_analysis.py"),
        ("audit:data-visualization", sys.executable, "tests/audit_figtool.py"),
        ("audit:slide-engine", slides_python, "tests/audit_slidetool.py"),
        ("audit:contract", sys.executable, "tests/audit_contract.py"),
        ("audit:buct-data", sys.executable, "tests/audit_buct_data.py"),
        ("audit:buct-figures", sys.executable, "tests/audit_buct_figures.py"),
        ("audit:buct-ppt", sys.executable, "tests/audit_buct_ppt.py"),
        ("audit:export-render", sys.executable, "tests/audit_export_render.py"),
        ("audit:model-benchmark", sys.executable, "tests/audit_model_benchmark.py"),
        ("audit:fuzz-robustness", sys.executable, "tests/fuzz_robustness.py"),
        ("selftest:agent-data", sys.executable, "submissions/agent-6aefb2fd/scripts/analyze.py"),
        ("selftest:cleaning", sys.executable, "submissions/challenge-a0e888fa/scripts/clean_data.py"),
        ("selftest:statistics", sys.executable, "submissions/challenge-c0e1e220/scripts/statcheck.py"),
        ("selftest:visualization", sys.executable, "submissions/challenge-9562cc8d/scripts/figtool.py"),
        ("selftest:series-style", sys.executable, "submissions/challenge-c6011c12/scripts/style_registry.py"),
        ("selftest:labels", sys.executable, "submissions/challenge-f2630d48/scripts/labelcheck.py"),
        ("selftest:export", sys.executable, "submissions/challenge-aa714625/scripts/export_artwork.py"),
        ("selftest:slides", slides_python, "submissions/ppt-c7b80f0d/scripts/slidetool.py"),
        ("selftest:contract", sys.executable, "submissions/agent-6aefb2fd/scripts/verify_contract.py"),
        ("check:packages", sys.executable, "tests/validate_submissions.py"),
        ("check:doc-flags", sys.executable, "tests/check_doc_flags.py"),
        ("check:harness", sys.executable, "tests/harness_smoke.py"),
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
                                "tail": [x for x in combined.splitlines() if x.strip()][-40:]})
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
            for line in r.get("head", []):
                print("  " + line)
            for line in r["tail"]:
                print("  " + line)
    print("ALL %d CHECKS PASSED (synthetic/local only)" % len(results) if ok else "CHECKS FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
