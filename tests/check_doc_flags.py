#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Doc/CLI consistency check: every --flag mentioned in SKILL.md / README.md must exist in some
script's --help output within the same package. Read-only; prints a JSON report."""
import json
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SUBS = os.path.join(ROOT, "submissions")
FLAG = re.compile(r"--[a-z][a-z0-9-]+")


def flags_of(script):
    r = subprocess.run([sys.executable, "-B", script, "--help"], capture_output=True, text=True, timeout=60)
    text = r.stdout + r.stderr
    flags = set(FLAG.findall(text))
    # argparse subparsers: flags of each subcommand appear only under "<script> <subcmd> --help"
    for m in re.finditer(r"\{([a-z0-9_,-]+)\}", text):
        for sub in m.group(1).split(","):
            if not sub or not re.fullmatch(r"[a-z0-9][a-z0-9-]*", sub):
                continue
            rs = subprocess.run([sys.executable, "-B", script, sub, "--help"], capture_output=True, text=True, timeout=60)
            flags |= set(FLAG.findall(rs.stdout + rs.stderr))
    return flags, r.returncode


def main():
    report = []
    for pkg in sorted(os.listdir(SUBS)):
        p = os.path.join(SUBS, pkg)
        if not os.path.isdir(p):
            continue
        help_flags = set()
        for f in sorted(os.listdir(os.path.join(p, "scripts"))):
            if f.endswith(".py"):
                fl, rc = flags_of(os.path.join(p, "scripts", f))
                help_flags |= fl
        missing = {}
        for doc in ("SKILL.md", "README.md"):
            text = open(os.path.join(p, doc), encoding="utf-8").read()
            doc_flags = set(FLAG.findall(text))
            miss = sorted(doc_flags - help_flags)
            if miss:
                missing[doc] = miss
        report.append({"package": pkg, "missing_flags": missing})
    ok = all(not r["missing_flags"] for r in report)
    print(json.dumps({"ok": ok, "report": report}, ensure_ascii=False, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
