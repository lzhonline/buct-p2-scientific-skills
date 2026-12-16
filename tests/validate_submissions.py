#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Validate exactly the 10 official BUCT Period-2 Skill packages.
Read-only checks; writes nothing except stdout JSON.
"""
import json
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # bohrium/buct-p2
SUBS = os.path.join(ROOT, "submissions")
EXPECTED = (
    "challenge-a0e888fa", "challenge-c0e1e220", "challenge-9562cc8d", "agent-6aefb2fd",
    "challenge-c6011c12", "challenge-f2630d48", "challenge-aa714625",
    "ppt-c7b80f0d", "ppt-6ad93034", "ppt-710fbc72",
)
PRIMARY = {
    "challenge-a0e888fa": ("clean_data.py",),
    "challenge-c0e1e220": ("statcheck.py",),
    "challenge-9562cc8d": ("figtool.py",),
    "agent-6aefb2fd": ("analyze.py",),
    "challenge-c6011c12": ("style_registry.py",),
    "challenge-f2630d48": ("labelcheck.py",),
    "challenge-aa714625": ("export_artwork.py",),
    "ppt-c7b80f0d": ("slidetool.py", "evidence_map.py"),
    "ppt-6ad93034": ("slidetool.py", "evidence_map.py"),
    "ppt-710fbc72": ("slidetool.py", "evidence_map.py"),
}
TEXT_EXT = {".md", ".txt", ".py", ".json", ".csv", ".yaml", ".yml", ".toml", ".svg", ".xml"}
FORBIDDEN_DIRS = {".selftest_tmp", "__pycache__", "_selftest_tmp", ".git", ".pytest_cache"}
PLACEHOLDER = re.compile(r"\b(TODO|TBD|FIXME|XXX|your[-_]token|REPLACE[-_]ME|<your)\b")
SECRET = re.compile(r"(?:gh[pousr]_[A-Za-z0-9]{12,}|github_pat_[A-Za-z0-9_]{12,}|sk-[A-Za-z0-9_-]{8,}|-----BEGIN [A-Z ]*PRIVATE KEY-----)")


def check_dir(pkg):
    problems = []
    files = []
    for dirpath, dirnames, filenames in os.walk(pkg):
        for d in list(dirnames):
            if d in FORBIDDEN_DIRS:
                problems.append("forbidden dir present: %s" % os.path.relpath(os.path.join(dirpath, d), pkg))
        for f in filenames:
            fp = os.path.join(dirpath, f)
            rel = os.path.relpath(fp, pkg).replace("\\", "/")
            if os.path.islink(fp):
                problems.append("symlink: %s" % rel)
            ext = os.path.splitext(f)[1].lower()
            if ext not in TEXT_EXT:
                problems.append("non-text extension: %s" % rel)
            size = os.path.getsize(fp)
            if size > 500 * 1024:
                problems.append("file > 500KB: %s (%d)" % (rel, size))
            try:
                with open(fp, "r", encoding="utf-8") as fh:
                    content = fh.read()
            except UnicodeDecodeError:
                problems.append("not valid UTF-8: %s" % rel)
                content = ""
            if PLACEHOLDER.search(content):
                problems.append("placeholder token in %s: %s" % (rel, PLACEHOLDER.search(content).group(0)))
            if SECRET.search(content):
                problems.append("possible credential in %s" % rel)
            files.append({"rel": rel, "size": size})
    n = len(files)
    total = sum(f["size"] for f in files)
    if n > 50:
        problems.append("more than 50 files: %d" % n)
    if total > 2 * 1024 * 1024:
        problems.append("total size > 2MB: %d" % total)
    # SKILL.md checks
    sp = os.path.join(pkg, "SKILL.md")
    if not os.path.exists(sp):
        problems.append("SKILL.md missing")
    else:
        s = open(sp, encoding="utf-8").read()
        if not s.startswith("---"):
            problems.append("SKILL.md missing YAML frontmatter")
        m = re.search(r"^---\s*\n(.*?)\n---\s*\n", s, re.S)
        if not m:
            problems.append("SKILL.md frontmatter not closed")
        else:
            fm = m.group(1)
            if not re.search(r"^name:\s*[a-z0-9][a-z0-9-]*\s*$", fm, re.M):
                problems.append("frontmatter name invalid")
            if not re.search(r"^description:\s*\S", fm, re.M):
                problems.append("frontmatter description missing")
    for need in ("README.md", "SUBMISSION.md", os.path.join("examples", "minimal_example.md")):
        if not os.path.exists(os.path.join(pkg, need)):
            problems.append("%s missing" % need)
    for primary in PRIMARY.get(os.path.basename(pkg), ()):
        if not os.path.isfile(os.path.join(pkg, "scripts", primary)):
            problems.append("primary script missing: scripts/%s" % primary)
    sp2 = os.path.join(pkg, "SUBMISSION.md")
    if os.path.exists(sp2):
        t = open(sp2, encoding="utf-8").read()
        for h in ("好任务", "好作品", "好效果"):
            if h not in t:
                problems.append("SUBMISSION.md missing section: %s" % h)
    scripts = os.path.join(pkg, "scripts")
    cli = []
    if os.path.isdir(scripts):
        for f in sorted(os.listdir(scripts)):
            if f.endswith(".py"):
                r = subprocess.run([sys.executable, "-B", os.path.join(scripts, f), "--help"],
                                   capture_output=True, text=True, timeout=60)
                cli.append({"script": f, "help_exit": r.returncode})
                if r.returncode != 0:
                    problems.append("--help failed for %s" % f)
    return {"package": os.path.basename(pkg), "n_files": n, "total_bytes": total,
            "files": files, "cli": cli, "problems": problems}


def main():
    actual = sorted(name for name in os.listdir(SUBS) if os.path.isdir(os.path.join(SUBS, name)))
    missing = sorted(set(EXPECTED) - set(actual))
    unexpected = sorted(set(actual) - set(EXPECTED))
    out = [check_dir(os.path.join(SUBS, pkg)) for pkg in EXPECTED if pkg in actual]
    ok = not missing and not unexpected and len(out) == 10 and all(not r["problems"] for r in out)
    print(json.dumps({"ok": ok, "expected_count": 10, "actual_count": len(actual),
                      "missing_packages": missing, "unexpected_packages": unexpected,
                      "packages": out}, ensure_ascii=False, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
