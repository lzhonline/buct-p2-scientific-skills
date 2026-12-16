#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Validate slide-plan evidence and emit a machine-readable evidence map.

This is a structural provenance check, not a scientific correctness check.
Existing plans may use ``evidence`` instead of ``sources`` and ``slide_id``
instead of ``id``. If both source aliases are present they must be identical,
so the original slidetool and this validator see the same evidence.

CLI:
  python evidence_map.py validate --plan plan.json --out evidence_map.json [--root /input]
  python evidence_map.py --self-test
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import re
import sys
import tempfile

LOCATOR_PATTERNS = {
    "page": re.compile(r"(?:\b(?:p|pp|page|pages)\s*\.?\s*\d+|第\s*\d+\s*页)", re.I),
    "figure": re.compile(r"(?:\b(?:fig|figure)\s*\.?\s*[a-z]?\d+|图\s*(?:[a-z]?\d+|[一二三四五六七八九十]+))", re.I),
    "table": re.compile(r"(?:\b(?:table|tab)\s*\.?\s*[a-z]?\d+|表\s*(?:[a-z]?\d+|[一二三四五六七八九十]+))", re.I),
    "section": re.compile(
        r"(?:\b(?:section|sec|chapter|chap|introduction|methods?|results?|discussion|appendix|supplement(?:ary)?)\b|"
        r"第\s*\d+\s*[章节]|章节|引言|方法|结果|讨论|附录|补充材料)", re.I),
    "data_file": re.compile(
        r"(?:^|[\\/])[^\\/]+\.(?:csv|tsv|txt|json|xlsx|xls|sqlite|db|npz|npy|parquet)(?:$|[#:])|"
        r"^[^\\/]+\.(?:csv|tsv|txt|json|xlsx|xls|sqlite|db|npz|npy|parquet)$", re.I),
}
CHECK_NAMES = (
    "stable_ids", "claims", "sources", "locators", "source_files",
    "figures", "notes", "version", "slide_count",
)


def _norm(value):
    return " ".join(str(value or "").split()).strip()


def _source_entries(slide):
    """Accept the new sources key and the slidetool-compatible evidence alias."""
    raw = slide.get("sources") if "sources" in slide else slide.get("evidence")
    if raw is None:
        return None
    return raw if isinstance(raw, list) else raw


def _locator_kinds(locator):
    return [kind for kind, pattern in LOCATOR_PATTERNS.items() if pattern.search(locator)]


def _resolve(root, value):
    if not value or re.match(r"^[a-z][a-z0-9+.-]*://", value, re.I):
        return None
    return value if os.path.isabs(value) else os.path.join(root, value)


def _bullet_text(bullet):
    return _norm(bullet.get("text")) if isinstance(bullet, dict) else _norm(bullet)


def _body_candidates(slide):
    title = _norm(slide.get("title"))
    subtitle = _norm(slide.get("subtitle"))
    bullets = [_bullet_text(item) for item in slide.get("bullets") or []]
    figure = slide.get("figure")
    caption = _norm(figure.get("caption")) if isinstance(figure, dict) else ""
    body = _norm(" ".join([subtitle] + bullets + [caption]))
    full = _norm(" ".join([title, subtitle] + bullets + [caption]))
    bullet_only = _norm(" ".join(bullets))
    return {value for value in (body, full, bullet_only) if value}


def _new_checks():
    return {name: {"pass": True, "errors": []} for name in CHECK_NAMES}


def validate_plan(plan, root=None, plan_path=None):
    """Return an evidence map; never infer that referenced science is true."""
    checks = _new_checks()
    mapped_slides = []

    def fail(check, message, slide_id=None, index=None):
        entry = {"code": check, "message": message}
        if slide_id is not None:
            entry["slide_id"] = slide_id
        if index is not None:
            entry["slide"] = index
        checks[check]["pass"] = False
        checks[check]["errors"].append(entry)

    if not isinstance(plan, dict):
        fail("sources", "plan must be a JSON object")
        slides = []
        meta = {}
    else:
        slides = plan.get("slides")
        meta = plan.get("meta") or {}
        if not isinstance(slides, list):
            fail("slide_count", "plan.slides must be an array")
            slides = []
        if not isinstance(meta, dict):
            fail("version", "plan.meta must be an object")
            meta = {}

    seen_ids = {}
    for index, slide in enumerate(slides, 1):
        if not isinstance(slide, dict):
            for check in ("stable_ids", "claims", "sources"):
                fail(check, "slide entry must be an object", index=index)
            continue
        slide_id = _norm(slide.get("id") or slide.get("slide_id"))
        claim = _norm(slide.get("claim"))
        notes = _norm(slide.get("notes"))
        if not slide_id:
            fail("stable_ids", "missing non-empty id (slide_id is accepted as an alias)", index=index)
        elif slide_id in seen_ids:
            fail("stable_ids", "duplicate slide id; first used on slide %d" % seen_ids[slide_id], slide_id, index)
        else:
            seen_ids[slide_id] = index
        if not claim:
            fail("claims", "missing page-level claim", slide_id or None, index)

        if ("sources" in slide and "evidence" in slide and
                slide.get("sources") != slide.get("evidence")):
            fail("sources", "sources and evidence aliases differ; keep them identical for slidetool compatibility",
                 slide_id or None, index)
        raw_sources = _source_entries(slide)
        sources_out = []
        seen_locators = {}
        if not isinstance(raw_sources, list):
            fail("sources", "sources must be an array (evidence is accepted as an alias)", slide_id or None, index)
            raw_sources = []
        elif not raw_sources:
            fail("sources", "sources array must not be empty", slide_id or None, index)
        for source_index, item in enumerate(raw_sources, 1):
            if not isinstance(item, dict):
                fail("sources", "source %d must be an object with source and locator" % source_index,
                     slide_id or None, index)
                continue
            source_name = _norm(item.get("source") or item.get("file") or item.get("path"))
            locator = _norm(item.get("locator"))
            kinds = _locator_kinds(locator)
            record = {
                "source": source_name,
                "locator": locator,
                "locator_kinds": kinds,
                "quote": item.get("quote"),
                "exists": None,
                "resolved_path": None,
            }
            if not source_name:
                fail("sources", "source %d has no source/file/path" % source_index, slide_id or None, index)
            if not locator:
                fail("locators", "source %d has an empty locator" % source_index, slide_id or None, index)
            elif not kinds:
                fail("locators", "locator must identify a page, figure, table, section, or data file: %s" % locator,
                     slide_id or None, index)
            duplicate_key = (source_name.casefold(), locator.casefold())
            if locator and duplicate_key in seen_locators:
                fail("locators", "duplicate source+locator on this slide; first occurrence is source %d" %
                     seen_locators[duplicate_key], slide_id or None, index)
            elif locator:
                seen_locators[duplicate_key] = source_index
            if root and source_name:
                resolved = _resolve(os.path.abspath(root), source_name)
                if resolved is not None:
                    record["resolved_path"] = os.path.abspath(resolved)
                    record["exists"] = os.path.isfile(resolved)
                    if not record["exists"]:
                        fail("source_files", "referenced source file does not exist: %s" % source_name,
                             slide_id or None, index)
            sources_out.append(record)

        figure = slide.get("figure")
        figure_out = None
        figure_present = ("figure" in slide and figure is not None and
                          figure is not False and figure != "")
        if figure_present:
            if isinstance(figure, str):
                figure = {"path": figure}
            if not isinstance(figure, dict):
                fail("figures", "figure must be a path string or an object", slide_id or None, index)
                figure = {}
            figure_path = _norm(figure.get("path"))
            origin = _norm(figure.get("origin") or figure.get("kind") or "paper_figure").lower()
            caption = _norm(figure.get("caption"))
            figure_out = {
                "path": figure_path, "origin": origin, "caption": caption,
                "exists": None, "resolved_path": None,
            }
            if not figure_path:
                fail("figures", "figure path is missing", slide_id or None, index)
            elif root:
                resolved = _resolve(os.path.abspath(root), figure_path)
                if resolved is not None:
                    figure_out["resolved_path"] = os.path.abspath(resolved)
                    figure_out["exists"] = os.path.isfile(resolved)
                    if not figure_out["exists"]:
                        fail("figures", "figure file does not exist: %s" % figure_path, slide_id or None, index)
            source_kinds = {kind for source in sources_out for kind in source["locator_kinds"]}
            schematic = origin in ("schematic", "diagram", "illustration", "示意图", "概念图")
            data_figure = origin in ("chart", "data_figure", "replotted", "数据图", "重绘图")
            if schematic:
                if not re.search(r"示意|概念|原理|schematic|concept|illustration", caption, re.I):
                    fail("figures", "schematic caption must explicitly distinguish it from experimental results",
                         slide_id or None, index)
            elif data_figure:
                if not ({"data_file", "figure"} & source_kinds):
                    fail("figures", "data/replotted figure needs a data-file or original-figure locator",
                         slide_id or None, index)
            elif "figure" not in source_kinds:
                fail("figures", "paper/experimental figure needs an original figure-number source locator",
                     slide_id or None, index)

        if notes and notes in _body_candidates(slide):
            fail("notes", "speaker notes exactly repeat the slide body (whitespace-normalized comparison)",
                 slide_id or None, index)
        mapped_slides.append({
            "slide": index, "id": slide_id or None, "title": _norm(slide.get("title")),
            "claim": claim, "sources": sources_out, "figure": figure_out,
            "notes_exactly_repeat_body": bool(notes and notes in _body_candidates(slide)),
        })

    version = _norm(meta.get("version") or (plan.get("version") if isinstance(plan, dict) else None))
    if not version:
        fail("version", "version metadata is required at meta.version (or top-level version)")
    history = plan.get("change_records", plan.get("versions")) if isinstance(plan, dict) else None
    if history is not None and not isinstance(history, list):
        fail("version", "change_records/versions must be an array when supplied")
    elif isinstance(history, list):
        for history_index, record in enumerate(history, 1):
            if not isinstance(record, dict):
                fail("version", "version history entry %d must be an object" % history_index)

    if isinstance(plan, dict) and "slide_count" in meta:
        try:
            declared = int(meta["slide_count"])
            if declared != len(slides):
                fail("slide_count", "meta.slide_count %d != actual slide count %d" % (declared, len(slides)))
        except (TypeError, ValueError):
            fail("slide_count", "meta.slide_count must be an integer")
    limit = None
    for container, key in ((meta, "max_slides"), (meta, "max_slide_count"), (meta, "page_limit"),
                           (plan, "max_slides"), (plan, "slide_limit"), (plan, "page_limit")):
        if isinstance(container, dict) and container.get(key) not in (None, ""):
            limit = container[key]
            break
    if limit is not None:
        try:
            maximum = int(limit)
            if maximum < 1:
                fail("slide_count", "slide limit must be positive")
            elif len(slides) > maximum:
                fail("slide_count", "slide count %d exceeds limit %d" % (len(slides), maximum))
        except (TypeError, ValueError):
            fail("slide_count", "slide limit must be an integer")

    errors = [dict(error, check=name) for name in CHECK_NAMES for error in checks[name]["errors"]]
    return {
        "schema_version": "1.0",
        "plan": os.path.abspath(plan_path) if plan_path else None,
        "root": os.path.abspath(root) if root else None,
        "all_pass": not errors,
        "summary": {
            "slide_count": len(mapped_slides),
            "source_count": sum(len(slide["sources"]) for slide in mapped_slides),
            "error_count": len(errors),
        },
        "checks": checks,
        "errors": errors,
        "slides": mapped_slides,
        "scientific_content_verified": False,
        "scope_note": "Structural checks only. all_pass does not verify scientific truth, source-content support, or visual rendering.",
    }


def _read_json(path):
    with open(path, "r", encoding="utf-8-sig") as handle:
        return json.load(handle)


def _write_json(path, value):
    target = os.path.abspath(path)
    parent = os.path.dirname(target)
    if parent:
        os.makedirs(parent, exist_ok=True)
    temporary = target + ".tmp"
    with open(temporary, "w", encoding="utf-8") as handle:
        json.dump(value, handle, ensure_ascii=False, indent=2, allow_nan=False)
        handle.write("\n")
    os.replace(temporary, target)


def _valid_fixture(root):
    return {
        "meta": {"title": "Synthetic", "audience": "test", "duration_min": 4,
                 "slide_count": 1, "max_slides": 2, "version": "v1"},
        "version": "v1",
        "change_records": [],
        "slides": [{
            "id": "result-01", "type": "content", "layout": "Title and Content",
            "title": "Synthetic result", "bullets": ["A short visible point"],
            "claim": "A synthetic claim, not a scientific finding",
            "sources": [{"source": "paper.pdf", "locator": "p.2 Fig.1", "quote": "synthetic"}],
            "figure": {"path": "figure.png", "origin": "paper_figure", "caption": "Synthetic Fig.1"},
            "notes": "Explain the test setup and transition without reading the bullet.",
        }],
    }


def _self_test():
    with tempfile.TemporaryDirectory(prefix="evidence_map_selftest_") as tmp:
        for name in ("paper.pdf", "figure.png"):
            with open(os.path.join(tmp, name), "w", encoding="utf-8") as handle:
                handle.write("synthetic fixture\n")
        plan = _valid_fixture(tmp)
        good = validate_plan(plan, root=tmp)
        assert good["all_pass"], good
        assert good["scientific_content_verified"] is False
        aliased = copy.deepcopy(plan)
        aliased["slides"][0]["evidence"] = aliased["slides"][0].pop("sources")
        assert validate_plan(aliased, root=tmp)["all_pass"]
        bad = copy.deepcopy(plan)
        bad["slides"][0].pop("id")
        bad["slides"][0]["claim"] = ""
        bad["slides"][0]["notes"] = "A short visible point"
        bad["slides"][0]["sources"] *= 2
        bad["meta"]["max_slides"] = 0
        bad_report = validate_plan(bad, root=tmp)
        assert not bad_report["all_pass"]
        failed = {error["check"] for error in bad_report["errors"]}
        assert {"stable_ids", "claims", "locators", "notes", "slide_count"} <= failed, bad_report
        out = os.path.join(tmp, "evidence_map.json")
        _write_json(out, bad_report)
        assert _read_json(out)["all_pass"] is False
    print("SELF-TEST PASSED: evidence map valid/invalid fixtures and evidence alias")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="Validate slide-plan evidence and write evidence_map.json")
    parser.add_argument("--self-test", action="store_true")
    subparsers = parser.add_subparsers(dest="command")
    validate = subparsers.add_parser("validate", help="validate a slide plan")
    validate.add_argument("--plan", required=True, help="input plan JSON")
    validate.add_argument("--out", required=True, help="output evidence_map JSON")
    validate.add_argument("--root", default=None, help="optional root for source/figure existence checks")
    args = parser.parse_args(argv)
    if args.self_test:
        return _self_test()
    if args.command != "validate":
        parser.print_help()
        return 2
    try:
        plan = _read_json(args.plan)
        if args.root is not None and not os.path.isdir(args.root):
            print(json.dumps({"error": "root is not a directory: %s" % args.root}, ensure_ascii=False), file=sys.stderr)
            return 2
        report = validate_plan(plan, root=args.root, plan_path=args.plan)
        _write_json(args.out, report)
        print(json.dumps({"out": os.path.abspath(args.out), "all_pass": report["all_pass"],
                          "error_count": report["summary"]["error_count"],
                          "scientific_content_verified": False}, ensure_ascii=False, indent=2))
        return 0 if report["all_pass"] else 1
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
