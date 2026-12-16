#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Build a literal label plan and audit Agent-supplied visual observations.

No translation or OCR is performed.  ``plan`` copies replacement/bilingual text
from case.json, JSON task files, JSON fenced blocks, or explicit Markdown tables.
``verify`` compares Unicode strings exactly; it cannot prove that an observation
was truthful, so the Agent must still inspect the real rendered output.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile

SOURCE_KEYS = ("source", "original", "from", "current", "incorrect", "before", "old", "原文", "错误文字")
TARGET_KEYS = ("expected", "target", "to", "corrected", "replacement", "after", "new", "text", "修正后", "目标文字")
ID_KEYS = ("id", "label_id", "key", "name")
COLLECTION_KEYS = {
    "replacements", "replacement_table", "label_replacements", "text_replacements",
    "corrections", "label_map", "labels", "bilingual", "bilingual_labels",
    "translations", "translation_table", "zh_en", "en_zh", "label_plan",
}
TARGET_LANGUAGE_KEYS = {"target_language", "target_languages", "output_language", "output_languages"}
LANGUAGE_ALIASES = {
    "zh": "zh", "zh-cn": "zh", "zh_cn": "zh", "chinese": "zh", "中文": "zh", "中": "zh",
    "en": "en", "en-us": "en", "en_us": "en", "english": "en", "英文": "en", "英语": "en", "英": "en",
}


def read_json(path):
    with open(path, "r", encoding="utf-8-sig") as handle:
        return json.load(handle)


def write_json(path, value):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(value, handle, ensure_ascii=False, indent=2, allow_nan=False)
        handle.write("\n")


def language(value):
    if not isinstance(value, str):
        return None
    token = value.strip().lower()
    if token in (" bilingual", "bilingual", "中英双语", "双语", "zh+en", "en+zh",
                 "chinese and english", "english and chinese", "中文和英文", "英文和中文"):
        return "bilingual"
    return LANGUAGE_ALIASES.get(token)


def languages_from(value):
    if isinstance(value, str):
        lang = language(value)
        return ["zh", "en"] if lang == "bilingual" else ([lang] if lang else [])
    if isinstance(value, list):
        result = []
        for item in value:
            for lang in languages_from(item):
                if lang not in result:
                    result.append(lang)
        return result
    return []


def walk_named(value, names):
    if isinstance(value, dict):
        for key, child in value.items():
            if str(key).lower() in names:
                yield child
            yield from walk_named(child, names)
    elif isinstance(value, list):
        for child in value:
            yield from walk_named(child, names)


def first_value(record, keys):
    for key in keys:
        if key in record and isinstance(record[key], str):
            return record[key]
    lowered = {str(k).lower(): v for k, v in record.items()}
    for key in keys:
        value = lowered.get(key.lower())
        if isinstance(value, str):
            return value
    return None


def bilingual_values(record):
    result = {}
    lowered = {str(k).lower(): v for k, v in record.items()}
    for lang, keys in (("zh", ("zh", "zh_cn", "zh-cn", "chinese", "中文")),
                       ("en", ("en", "en_us", "en-us", "english", "英文"))):
        for key in keys:
            value = lowered.get(key.lower())
            if isinstance(value, str):
                result[lang] = value
                break
    return result


def records_from(collection, target_languages):
    """Copy explicitly supplied label text into canonical records."""
    output = []

    def add(record, fallback_id=None, forced_language=None):
        if isinstance(record, str):
            if len(target_languages) == 1 or forced_language:
                output.append({"id": fallback_id or "label_%03d" % (len(output) + 1),
                               "expected": record,
                               "language": forced_language or target_languages[0]})
            return
        if not isinstance(record, dict):
            return
        base_id = first_value(record, ID_KEYS) or fallback_id or "label_%03d" % (len(output) + 1)
        source = first_value(record, SOURCE_KEYS)
        bilingual = bilingual_values(record)
        if bilingual:
            for lang in target_languages:
                if lang in bilingual:
                    suffix = ":" + lang if len(target_languages) > 1 else ""
                    output.append({"id": base_id + suffix, "source": source,
                                   "expected": bilingual[lang], "language": lang})
            return
        expected = first_value(record, TARGET_KEYS)
        if expected is None:
            return
        lang = language(first_value(record, ("language", "lang", "语言"))) or forced_language
        if lang == "bilingual":
            lang = None
        if lang is None and len(target_languages) == 1:
            lang = target_languages[0]
        output.append({"id": base_id, "source": source, "expected": expected, "language": lang})

    if isinstance(collection, dict):
        bilingual = bilingual_values(collection)
        if bilingual or first_value(collection, TARGET_KEYS) is not None:
            add(collection)
        else:
            for source, target in collection.items():
                if isinstance(target, dict):
                    record = dict(target)
                    record.setdefault("source", source)
                    record.setdefault("id", str(source))
                    add(record)
                elif isinstance(target, str):
                    add({"id": str(source), "source": source, "expected": target})
    elif isinstance(collection, list):
        for index, record in enumerate(collection):
            add(record, "label_%03d" % (index + 1))
    # Keep exact duplicate declarations out, but never deduplicate different text.
    unique = []
    seen = set()
    for record in output:
        marker = (record.get("id"), record.get("expected"), record.get("language"))
        if marker not in seen:
            seen.add(marker)
            unique.append(record)
    return unique


def markdown_tables(text):
    lines = text.splitlines()
    for index in range(len(lines) - 1):
        if "|" not in lines[index] or not re.match(r"^\s*\|?\s*:?-+", lines[index + 1]):
            continue
        def cells(line):
            return [part.strip() for part in line.strip().strip("|").split("|")]
        headers = cells(lines[index])
        rows = []
        cursor = index + 2
        while cursor < len(lines) and "|" in lines[cursor]:
            values = cells(lines[cursor])
            if len(values) == len(headers):
                rows.append(dict(zip(headers, values)))
            cursor += 1
        lower = [h.lower() for h in headers]
        has_target = any(h in TARGET_KEYS or h in ("zh", "zh_cn", "chinese", "中文", "en", "english", "英文") for h in lower)
        zh_headers = {"zh", "zh_cn", "zh-cn", "chinese", "中文"}
        en_headers = {"en", "en_us", "en-us", "english", "英文"}
        has_bilingual_columns = bool(set(lower) & zh_headers) and bool(set(lower) & en_headers)
        has_source = any(h in SOURCE_KEYS for h in lower) or has_bilingual_columns
        if has_target and has_source:
            for row in rows:
                yield row


def json_blocks(text):
    for match in re.finditer(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S | re.I):
        try:
            yield json.loads(match.group(1))
        except json.JSONDecodeError:
            continue


def load_case_materials(value):
    if os.path.isdir(value):
        directory = value
        case_file = os.path.join(directory, "case.json")
        task_file = os.path.join(directory, "task.md")
    else:
        case_file = value
        directory = os.path.dirname(os.path.abspath(value))
        task_file = os.path.join(directory, "task.md")
    case = read_json(case_file) if os.path.isfile(case_file) else {}
    task_text = ""
    if os.path.isfile(task_file):
        with open(task_file, "r", encoding="utf-8-sig") as handle:
            task_text = handle.read()
    # A JSON task supplied directly is also accepted.
    if str(value).lower().endswith(".json") and os.path.basename(value).lower().startswith("task"):
        task_object = read_json(value)
        case = {"task": task_object}
    return case, task_text


def build_plan(case_value):
    case, task_text = load_case_materials(case_value)
    targets = []
    for key in TARGET_LANGUAGE_KEYS:
        for value in walk_named(case, {key}):
            for lang in languages_from(value):
                if lang not in targets:
                    targets.append(lang)
    # A top-level language field is explicit enough; nested per-label fields are not global targets.
    if isinstance(case, dict):
        for lang in languages_from(case.get("language", case.get("languages"))):
            if lang not in targets:
                targets.append(lang)
    for text in (task_text,):
        for match in re.finditer(r"(?:目标语言|输出语言|target language|output language)\s*[:：]\s*([^\n。;；]+)", text, re.I):
            for lang in languages_from(match.group(1).strip()):
                if lang not in targets:
                    targets.append(lang)
        for obj in json_blocks(text):
            for key in TARGET_LANGUAGE_KEYS:
                for value in walk_named(obj, {key}):
                    for lang in languages_from(value):
                        if lang not in targets:
                            targets.append(lang)
    if not targets:
        raise ValueError("target language is not explicitly declared in case/task")

    labels = []
    for collection in walk_named(case, COLLECTION_KEYS):
        labels.extend(records_from(collection, targets))
    for obj in json_blocks(task_text):
        for collection in walk_named(obj, COLLECTION_KEYS):
            labels.extend(records_from(collection, targets))
    for row in markdown_tables(task_text):
        labels.extend(records_from(row, targets))
    unique = []
    seen = set()
    for label in labels:
        marker = (label.get("id"), label.get("expected"), label.get("language"))
        if marker not in seen:
            seen.add(marker)
            unique.append(label)
    labels = unique
    if not labels:
        raise ValueError("no explicit replacement/bilingual label table found; refusing to invent translations")
    for label in labels:
        if not label.get("expected") or label.get("language") not in targets:
            raise ValueError("every planned label needs exact expected text and a requested language: %r" % label)
    case_id = case.get("case_id", case.get("id", "unknown")) if isinstance(case, dict) else "unknown"
    return {
        "schema_version": "1.0", "case_id": str(case_id), "target_languages": targets,
        "labels": labels, "translation_performed": False,
        "comparison": "exact Unicode string equality; digits, symbols, case, subscripts, units and qualifiers are significant",
    }


def layout_check(observed, names):
    containers = [observed]
    for key in ("layout", "layout_checks", "checks"):
        if isinstance(observed.get(key), dict):
            containers.append(observed[key])
    lowered_names = {name.lower() for name in names}
    for container in containers:
        for key, value in container.items():
            if str(key).lower() not in lowered_names:
                continue
            if isinstance(value, bool):
                return {"recorded": True, "pass": value, "measured": value}
            if isinstance(value, list):
                return {"recorded": True, "pass": len(value) == 0, "measured": value}
            if isinstance(value, dict):
                recorded = value.get("checked") is True or "issues" in value or "pass" in value
                issues = value.get("issues")
                passed = value.get("pass")
                if passed is None and isinstance(issues, list):
                    passed = len(issues) == 0
                return {"recorded": recorded, "pass": passed is True, "measured": value}
            return {"recorded": True, "pass": False, "measured": value}
    return {"recorded": False, "pass": False, "measured": None}


def verify_plan(plan, observed):
    errors = []
    checks = []

    def add(name, passed, measured, note=None):
        checks.append({"name": name, "required": True, "measured": measured,
                       "pass": bool(passed), **({"note": note} if note else {})})

    expected = plan.get("labels", [])
    targets = plan.get("target_languages", [])
    if not isinstance(expected, list) or not expected:
        errors.append("plan.labels must be a non-empty array")
        expected = []
    if not isinstance(targets, list) or not targets or any(item not in ("zh", "en") for item in targets):
        errors.append("plan.target_languages must explicitly contain zh and/or en")
        targets = []
    raw_labels = observed.get("labels", observed.get("observed"))
    if isinstance(raw_labels, dict):
        raw_labels = [{"id": key, "text": value} for key, value in raw_labels.items()]
    if not isinstance(raw_labels, list):
        raw_labels = []
        errors.append("observed.labels must be an array or id-to-text object")
    actual = {}
    duplicates = []
    for index, record in enumerate(raw_labels):
        if not isinstance(record, dict):
            errors.append("observed label %d is not an object" % index)
            continue
        lid = record.get("id", record.get("label_id"))
        text = record.get("text", record.get("observed", record.get("value")))
        lang = language(record.get("language", record.get("lang")))
        if not isinstance(lid, str) or not lid:
            errors.append("observed label %d has no id" % index)
            continue
        if lid in actual:
            duplicates.append(lid)
        actual[lid] = {"text": text, "language": lang}
    plan_errors = []
    valid_expected = []
    for index, record in enumerate(expected):
        if not isinstance(record, dict):
            plan_errors.append("plan label %d is not an object" % index)
            continue
        lid = record.get("id")
        wanted_text = record.get("expected")
        wanted_language = record.get("language")
        if not isinstance(lid, str) or not lid.strip():
            plan_errors.append("plan label %d has no non-empty string id" % index)
            continue
        if not isinstance(wanted_text, str) or not wanted_text:
            plan_errors.append("plan label %s has no non-empty expected string" % lid)
            continue
        if wanted_language not in ("zh", "en") or wanted_language not in targets:
            plan_errors.append("plan label %s has invalid/unrequested language %r" % (lid, wanted_language))
            continue
        valid_expected.append(record)
    add("plan_label_schema", not plan_errors and len(valid_expected) == len(expected), plan_errors)
    errors.extend(plan_errors)
    expected_ids = [record.get("id") for record in valid_expected]
    expected_duplicates = sorted({lid for lid in expected_ids if expected_ids.count(lid) > 1})
    expected_by_id = {record["id"]: record for record in valid_expected}
    missing = [lid for lid in expected_by_id if lid not in actual]
    unexpected = [lid for lid in actual if lid not in expected_by_id]
    mismatches = []
    wrong_languages = []
    for lid, wanted in expected_by_id.items():
        if lid not in actual:
            continue
        got = actual[lid]
        # Deliberately no whitespace, Unicode compatibility, number, or case normalization.
        if got["text"] != wanted["expected"]:
            mismatches.append({"id": lid, "expected": wanted["expected"], "observed": got["text"]})
        if got["language"] != wanted["language"]:
            wrong_languages.append({"id": lid, "expected": wanted["language"], "observed": got["language"]})
    extra_recorded = "extra_labels" in observed or "extras" in observed
    declared_extra = observed.get("extra_labels", observed.get("extras", []))
    if not isinstance(declared_extra, list):
        errors.append("extra_labels must be an explicitly recorded array")
        declared_extra = []
    if not extra_recorded:
        errors.append("extra_labels must be explicitly recorded")
    unrequested_recorded = "unrequested_languages" in observed
    declared_unrequested = observed.get("unrequested_languages", [])
    if not isinstance(declared_unrequested, list):
        errors.append("unrequested_languages must be an explicitly recorded array")
        declared_unrequested = []
    if not unrequested_recorded:
        errors.append("unrequested_languages must be explicitly recorded")
    unrequested = wrong_languages + [{"declared": item} for item in declared_unrequested]
    add("missing_labels", not missing, missing)
    add("unexpected_or_extra_labels", not unexpected and not declared_extra and not duplicates and not expected_duplicates and extra_recorded,
        {"unexpected_ids": unexpected, "extra_labels": declared_extra, "duplicate_observed_ids": duplicates,
         "duplicate_plan_ids": expected_duplicates, "explicitly_recorded": extra_recorded})
    add("exact_label_text", not mismatches, mismatches,
        "Exact comparison preserves digits, symbols, subscripts, units and scientific qualifiers.")
    add("requested_languages_only", not unrequested and unrequested_recorded,
        {"items": unrequested, "explicitly_recorded": unrequested_recorded})
    for canonical, aliases in (
        ("line_breaks", ("line_breaks", "linebreaks", "换行")),
        ("overlap", ("overlap", "overlaps", "重叠")),
        ("occlusion", ("occlusion", "occlusions", "遮挡")),
        ("non_target_changes", ("non_target_changes", "non_target_change", "非目标改变")),
    ):
        result = layout_check(observed, aliases)
        add(canonical, result["recorded"] and result["pass"], result["measured"],
            "Must be explicitly recorded from Agent visual review; pass means no unresolved issue." if not result["recorded"] else None)
    reviewed_output = observed.get("reviewed_output")
    method = observed.get("observation_method")
    add("real_output_visual_review", bool(reviewed_output) and method == "agent_visual_review",
        {"reviewed_output": reviewed_output, "observation_method": method},
        "This is a provenance declaration, not OCR or independent proof of visual truth.")
    errors.extend(["missing labels: %s" % missing] if missing else [])
    errors.extend(["unexpected labels: %s" % unexpected] if unexpected else [])
    errors.extend(["exact text mismatch: %s" % item["id"] for item in mismatches])
    errors.extend(["wrong/unrequested language: %s" % item.get("id", "declared") for item in unrequested])
    errors.extend(["layout/review check failed: %s" % item["name"] for item in checks if not item["pass"] and item["name"] not in {
        "missing_labels", "unexpected_or_extra_labels", "exact_label_text", "requested_languages_only"
    }])
    return {
        "pass": not errors and all(item["pass"] for item in checks),
        "case_id": plan.get("case_id"), "target_languages": targets,
        "checks": checks, "errors": errors,
        "note": "Audit of supplied observations only; no OCR, translation, rendering, or image editing was executed.",
    }


def command_plan(args):
    plan = build_plan(args.case)
    write_json(args.out, plan)
    print(json.dumps({"ok": True, "out": args.out, "label_count": len(plan["labels"]),
                      "target_languages": plan["target_languages"], "translation_performed": False}, ensure_ascii=False, indent=2))
    return 0


def command_verify(args):
    try:
        plan = read_json(args.plan)
        observed = read_json(args.observed)
        if not isinstance(plan, dict) or not isinstance(observed, dict):
            raise ValueError("plan and observed roots must be objects")
        audit = verify_plan(plan, observed)
    except Exception as exc:
        audit = {"pass": False, "checks": [{"name": "input", "required": True, "measured": None, "pass": False}],
                 "errors": [str(exc)], "note": "Verification failed before comparison; no OCR was performed."}
    write_json(args.out, audit)
    print(json.dumps(audit, ensure_ascii=False, indent=2))
    return 0 if audit["pass"] else 1


def _self_test():
    with tempfile.TemporaryDirectory(prefix="labelcheck_selftest_") as tmp:
        case = {
            "case_id": "synthetic-label", "target_language": "en",
            "replacements": [
                {"id": "title", "from": "Control", "to": "Control (n = 3)"},
                {"id": "axis", "from": "bad", "to": "H₂O at 25 °C"},
            ],
        }
        case_file = os.path.join(tmp, "case.json")
        write_json(case_file, case)
        plan = build_plan(case_file)
        assert [item["expected"] for item in plan["labels"]] == ["Control (n = 3)", "H₂O at 25 °C"]
        clean_layout = {name: {"checked": True, "issues": []} for name in
                        ("line_breaks", "overlap", "occlusion", "non_target_changes")}
        observed = {
            "reviewed_output": "real-output.svg", "observation_method": "agent_visual_review",
            "labels": [{"id": item["id"], "text": item["expected"], "language": "en"} for item in plan["labels"]],
            "extra_labels": [], "unrequested_languages": [], "layout": clean_layout,
        }
        assert verify_plan(plan, observed)["pass"]
        failures = 0
        changed = json.loads(json.dumps(observed)); changed["labels"][0]["text"] = "Control (n=3)"
        assert not verify_plan(plan, changed)["pass"]; failures += 1
        changed = json.loads(json.dumps(observed)); changed["labels"].pop()
        assert not verify_plan(plan, changed)["pass"]; failures += 1
        changed = json.loads(json.dumps(observed)); changed["labels"][0]["language"] = "zh"
        assert not verify_plan(plan, changed)["pass"]; failures += 1
        changed = json.loads(json.dumps(observed)); changed["extra_labels"] = ["unrequested"]
        assert not verify_plan(plan, changed)["pass"]; failures += 1
        changed = json.loads(json.dumps(observed)); del changed["layout"]["overlap"]
        assert not verify_plan(plan, changed)["pass"]; failures += 1
        changed = json.loads(json.dumps(observed)); changed["layout"]["non_target_changes"] = {"checked": True, "issues": ["arrow moved"]}
        assert not verify_plan(plan, changed)["pass"]; failures += 1
        print(json.dumps({"ok": True, "exact_comparison": True, "failing_cases_detected": failures,
                          "translation_performed": False, "ocr_performed": False}, ensure_ascii=False, indent=2))
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="Literal scientific label planning and Agent-observation audit (no OCR/translation)")
    sub = parser.add_subparsers(dest="command")
    plan = sub.add_parser("plan")
    plan.add_argument("--case", required=True, help="case.json, task JSON, or input directory")
    plan.add_argument("--out", required=True)
    verify = sub.add_parser("verify")
    verify.add_argument("--plan", required=True)
    verify.add_argument("--observed", required=True)
    verify.add_argument("--out", required=True, help="label_audit.json path")
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.self_test:
            return _self_test()
        if args.command == "plan":
            return command_plan(args)
        if args.command == "verify":
            return command_verify(args)
        parser.error("use plan, verify, or --self-test")
    except Exception as exc:
        print(json.dumps({"ok": False, "error": str(exc), "translation_performed": False}, ensure_ascii=False, indent=2))
        return 2


if __name__ == "__main__":
    sys.exit(main())
