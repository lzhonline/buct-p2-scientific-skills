#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Run explicit external baseline/skill commands; never simulate model output.

The built-in score is only agreement with user-supplied reference fields.  It is
not a scientific-quality metric and no improvement direction is inferred.
"""
import argparse
import copy
import datetime
import hashlib
import json
import math
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time

SCHEMA_VERSION = 1
CONDITIONS = ("baseline", "skill")
STATUSES = ("not_run", "model_unavailable", "execution_failed", "scored")
PLACEHOLDERS = ("case", "input", "work", "output", "skill", "package",
                "condition", "repetition")
SCORER_PLACEHOLDERS = PLACEHOLDERS + ("result", "reference", "score")
UNKNOWN_PLACEHOLDER = re.compile(r"\{[A-Za-z_][A-Za-z0-9_]*\}")
SECRET_TEXT = re.compile(
    r"(?:-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?"
    r"(?:-----END [A-Z ]*PRIVATE KEY-----|$)|"
    r"gh[pousr]_[A-Za-z0-9]{12,}|github_pat_[A-Za-z0-9_]{12,}|"
    r"sk-[A-Za-z0-9_-]{8,}|(?i:\bBearer\s+[A-Za-z0-9._~+/-]+=*)|"
    r"(?i:(?:api[_-]?key|access[_-]?token|auth[_-]?token|secret|password|"
    r"authorization|credential)\s*['\"]?\s*[:=]\s*['\"]?[^\s,'\"]+))"
)
SECRET_KEY = re.compile(
    r"(?i)(?:^|_)(?:api_?key|access_?token|auth_?token|token|secret|"
    r"password|authorization|credential|private_?key)(?:$|_)"
)


class BenchmarkError(Exception):
    """Invalid benchmark input or framework operation."""


def utc_now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def strict_float(text):
    value = float(text)
    if not math.isfinite(value):
        raise ValueError("non-finite JSON number")
    return value


def reject_constant(text):
    raise ValueError("non-finite JSON constant: %s" % text)


def load_json(path):
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return json.load(handle, parse_float=strict_float,
                             parse_constant=reject_constant)
    except (OSError, UnicodeError, ValueError) as exc:
        raise BenchmarkError("cannot read valid finite JSON: %s (%s)" %
                             (path, type(exc).__name__))


def write_json(path, value):
    text = json.dumps(value, ensure_ascii=False, indent=2,
                      allow_nan=False) + "\n"
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def resolve_path(base, value):
    """Resolve a path against base without first resolving it against the CWD."""
    expanded = os.path.expanduser(os.path.expandvars(str(value)))
    if not os.path.isabs(expanded):
        expanded = os.path.join(base, expanded)
    return os.path.normpath(os.path.abspath(expanded))


def resolve_from(base, value):
    if not isinstance(value, str) or not value.strip():
        raise BenchmarkError("path values must be non-empty strings")
    return resolve_path(base, value)


def safe_name(value):
    text = re.sub(r"[^A-Za-z0-9_.-]+", "_", value).strip("._")
    return (text or "case")[:64]


def sanitize(value, key=None):
    """Redact credentials without changing data used by an external scorer."""
    normalized_key = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", str(key)) if key is not None else None
    normalized_key = re.sub(r"[-\s]+", "_", normalized_key) if normalized_key is not None else None
    if normalized_key is not None and SECRET_KEY.search(normalized_key):
        return "<redacted>"
    if isinstance(value, dict):
        return {str(k): sanitize(v, str(k)) for k, v in value.items()}
    if isinstance(value, list):
        return [sanitize(v) for v in value]
    if isinstance(value, tuple):
        return [sanitize(v) for v in value]
    if isinstance(value, str):
        return SECRET_TEXT.sub("<redacted>", value)
    return value


def command_tokens(template):
    if isinstance(template, (list, tuple)):
        valid = bool(template)
        for value in template:
            if isinstance(value, bool) or not isinstance(value, (str, int, float)):
                valid = False
            elif isinstance(value, float) and not math.isfinite(value):
                valid = False
        if not valid:
            raise BenchmarkError("command arrays must be non-empty finite scalar arrays")
        return [str(v) for v in template]
    if not isinstance(template, str) or not template.strip():
        raise BenchmarkError("commands must be non-empty strings or arrays")
    try:
        tokens = shlex.split(template, posix=(os.name != "nt"))
    except ValueError as exc:
        raise BenchmarkError("cannot parse command template (%s)" % type(exc).__name__)
    if os.name == "nt":
        # posix=False preserves surrounding quotes; subprocess needs them removed.
        tokens = [t[1:-1] if len(t) >= 2 and t[0] == t[-1] and t[0] in "\"'"
                  else t for t in tokens]
    if not tokens:
        raise BenchmarkError("empty command template")
    return tokens


def fill_command(template, values, allowed=PLACEHOLDERS):
    argv = []
    for original in command_tokens(template):
        for match in UNKNOWN_PLACEHOLDER.finditer(original):
            name = match.group(0)[1:-1]
            if name not in allowed:
                raise BenchmarkError("unknown command placeholder: %s" % match.group(0))

        def replace(match):
            name = match.group(0)[1:-1]
            if name not in values:
                raise BenchmarkError("missing command placeholder value: %s" % name)
            return str(values[name])

        # Substitute the original template once. Placeholder-like text in a case
        # ID or path is data and must never be expanded a second time.
        argv.append(UNKNOWN_PLACEHOLDER.sub(replace, original))
    return argv


def template_has(template, placeholder):
    tokens = command_tokens(template)
    needle = "{%s}" % placeholder
    return any(needle in token for token in tokens)


def select_command(config, case, condition, cli_commands):
    cli_value = cli_commands.get(condition)
    if cli_value is not None:
        return cli_value
    specific = "%s_command" % condition
    for source in (case, config):
        if source.get(specific) is not None:
            return source[specific]
        for key in ("commands", "command"):
            group = source.get(key)
            if isinstance(group, dict) and group.get(condition) is not None:
                return group[condition]
        if isinstance(source.get("command"), (str, list, tuple)):
            return source["command"]
    return None


def select_score_command(config, case, cli_value):
    if cli_value is not None:
        return cli_value
    for source in (case, config):
        if source.get("score_command") is not None:
            return source["score_command"]
        scoring = source.get("scoring")
        if isinstance(scoring, dict) and scoring.get("command") is not None:
            return scoring["command"]
    return None


def contract_fields(case):
    fields = case.get("contract_fields")
    if fields is None:
        contract = case.get("output_contract")
        if isinstance(contract, dict):
            fields = contract.get("fields")
    if fields is None:
        return []
    if isinstance(fields, dict):
        fields = list(fields)
    if not isinstance(fields, list) or not all(isinstance(v, str) and v for v in fields):
        raise BenchmarkError("contract_fields must be a string array or field mapping")
    if len(set(fields)) != len(fields):
        raise BenchmarkError("contract_fields contains duplicates")
    return list(fields)


def normalize_cases(config, base):
    if not isinstance(config, dict):
        raise BenchmarkError("benchmark JSON must be an object")
    raw_cases = config.get("cases")
    if raw_cases is None:
        raw_cases = [config]
    if not isinstance(raw_cases, list) or not raw_cases:
        raise BenchmarkError("cases must be a non-empty array")
    cases = []
    seen = set()
    for raw in raw_cases:
        if not isinstance(raw, dict):
            raise BenchmarkError("each case must be an object")
        case_id = raw.get("case_id")
        package = raw.get("package")
        fixture = raw.get("input", raw.get("input_fixture"))
        if not isinstance(case_id, str) or not case_id.strip():
            raise BenchmarkError("each case requires a non-empty case_id")
        if case_id in seen:
            raise BenchmarkError("duplicate case_id: %s" % case_id)
        seen.add(case_id)
        if not isinstance(package, str) or not package.strip():
            raise BenchmarkError("each case requires a package path")
        if fixture is None:
            raise BenchmarkError("each case requires input or input_fixture")
        if "reference_metrics" not in raw:
            raise BenchmarkError("each case requires reference_metrics (null needs a scorer)")
        reference = raw["reference_metrics"]
        if isinstance(reference, str):
            reference = load_json(resolve_from(base, reference))
        if reference is not None and not isinstance(reference, dict):
            raise BenchmarkError("reference_metrics must be an object, path, or null")
        normalized = copy.deepcopy(raw)
        normalized.update({
            "case_id": case_id,
            "package": package,
            "package_path": resolve_from(base, package),
            "input_fixture": fixture,
            "input_path": resolve_from(base, fixture),
            "reference_metrics": copy.deepcopy(reference),
            "contract_fields": contract_fields(raw),
        })
        cases.append(normalized)
    return cases


def initial_record(case, condition, repetition, expected_fields):
    return {
        "case_id": case["case_id"],
        "condition": condition,
        "repetition": repetition,
        "status": "not_run",
        "reason": None,
        "error_stage": None,
        "error": None,
        "command_template_provided": False,
        "command_attempted": False,
        "command_executed": False,
        "exit_code": None,
        "scorer_command_attempted": False,
        "scorer_command_executed": False,
        "scorer_exit_code": None,
        "started_at": None,
        "time_seconds": 0.0,
        "scoring_time_seconds": 0.0,
        "work_dir": None,
        "input": None,
        "output_dir": None,
        "skill_dir": None,
        "result_json": {"path": None, "exists": False, "valid": False,
                        "size_bytes": None, "sha256": None, "data": None},
        "artifacts": [],
        "contract_coverage": {
            "expected_fields": list(expected_fields),
            "present_fields": [],
            "missing_fields": list(expected_fields),
            "fraction": None,
        },
        "score": None,
    }


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def collect_artifacts(output_dir):
    artifacts = []
    for dirpath, dirnames, filenames in os.walk(output_dir):
        dirnames.sort()
        for filename in sorted(filenames):
            path = os.path.join(dirpath, filename)
            if not os.path.isfile(path):
                continue
            rel = os.path.relpath(path, output_dir).replace(os.sep, "/")
            if rel == "result.json":
                continue
            artifacts.append({"path": rel, "size_bytes": os.path.getsize(path),
                              "sha256": sha256_file(path)})
    return artifacts


def inspect_result(result_path):
    metadata = {"path": result_path, "exists": os.path.isfile(result_path),
                "valid": False, "size_bytes": None, "sha256": None, "data": None}
    if not metadata["exists"]:
        return metadata, "result.json was not produced"
    metadata["size_bytes"] = os.path.getsize(result_path)
    metadata["sha256"] = sha256_file(result_path)
    try:
        data = load_json(result_path)
    except BenchmarkError:
        return metadata, "result.json is not valid finite UTF-8 JSON"
    if not isinstance(data, dict):
        return metadata, "result.json must contain a JSON object"
    metadata["valid"] = True
    metadata["data"] = data
    return metadata, None


def coverage(result_data, expected):
    if not isinstance(result_data, dict):
        present = []
    else:
        present = [field for field in expected
                   if field in result_data and result_data[field] is not None]
    return {
        "expected_fields": list(expected),
        "present_fields": present,
        "missing_fields": [field for field in expected if field not in present],
        "fraction": (len(present) / len(expected)) if expected else None,
    }


def scoring_options(config, case, args):
    options = {}
    for source in (config, case):
        scoring = source.get("scoring")
        if isinstance(scoring, dict):
            options.update(scoring)
    abs_tol = options.get("abs_tol", options.get("absolute_tolerance", 0.0))
    rel_tol = options.get("rel_tol", options.get("relative_tolerance", 0.0))
    if args.abs_tol is not None:
        abs_tol = args.abs_tol
    if args.rel_tol is not None:
        rel_tol = args.rel_tol
    for name, value in (("abs_tol", abs_tol), ("rel_tol", rel_tol)):
        if isinstance(value, bool) or not isinstance(value, (int, float)) \
                or not math.isfinite(value) or value < 0:
            raise BenchmarkError("%s must be a finite non-negative number" % name)
    fields = options.get("field_tolerances", options.get("fields", {}))
    if not isinstance(fields, dict):
        raise BenchmarkError("field_tolerances must be an object")
    return float(abs_tol), float(rel_tol), fields


def field_tolerances(spec, abs_tol, rel_tol):
    if spec is None:
        spec = {}
    if isinstance(spec, (int, float)) and not isinstance(spec, bool):
        spec = {"abs_tol": spec}
    if not isinstance(spec, dict):
        raise BenchmarkError("per-field tolerance must be a number or object")
    absolute = spec.get("abs_tol", spec.get("absolute", abs_tol))
    relative = spec.get("rel_tol", spec.get("relative", rel_tol))
    for value in (absolute, relative):
        if isinstance(value, bool) or not isinstance(value, (int, float)) \
                or not math.isfinite(value) or value < 0:
            raise BenchmarkError("field tolerances must be finite and non-negative")
    return float(absolute), float(relative)


def is_number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return not isinstance(value, float) or math.isfinite(value)


def finite_difference(left, right):
    try:
        difference = left - right
    except (OverflowError, TypeError, ValueError) as exc:
        raise BenchmarkError("numeric difference is not finite") from exc
    if isinstance(difference, float) and not math.isfinite(difference):
        raise BenchmarkError("numeric difference is not finite")
    return difference


def reference_score(result, reference, config, case, args):
    if not isinstance(reference, dict) or not reference:
        raise BenchmarkError("built-in scoring needs a non-empty reference_metrics object")
    abs_tol, rel_tol, field_specs = scoring_options(config, case, args)
    details = {}
    numeric_values = {}
    matched = 0
    for field, expected in reference.items():
        present = field in result
        actual = result.get(field)
        field_abs, field_rel = field_tolerances(field_specs.get(field), abs_tol, rel_tol)
        detail = {"reference": expected, "actual": actual if present else None,
                  "present": present, "match": False,
                  "abs_tol": field_abs, "rel_tol": field_rel}
        if present and is_number(expected) and is_number(actual):
            detail["abs_error"] = abs(finite_difference(actual, expected))
            try:
                detail["match"] = math.isclose(
                    actual, expected, rel_tol=field_rel, abs_tol=field_abs)
            except OverflowError as exc:
                raise BenchmarkError("numeric comparison overflow") from exc
            numeric_values[field] = actual
        elif present:
            detail["match"] = actual == expected
            if is_number(actual):
                numeric_values[field] = actual
        if detail["match"]:
            matched += 1
        details[field] = detail
    total = len(reference)
    return {
        "kind": "reference_metrics",
        "metrics": details,
        "values": numeric_values,
        "matched_fields": matched,
        "reference_field_count": total,
        "match_fraction": matched / total,
        "all_reference_fields_match": matched == total,
    }


def metric_values(score):
    if not isinstance(score, dict):
        return {}
    values = score.get("values")
    if values is None:
        values = score.get("metrics")
    if not isinstance(values, dict):
        return {}
    answer = {}
    for key, value in values.items():
        if is_number(value):
            answer[str(key)] = value
        elif isinstance(value, dict) and is_number(value.get("actual")):
            answer[str(key)] = value["actual"]
    return answer


def prepare_fixture(source, run_dir):
    destination = os.path.join(run_dir, "input")
    if os.path.isdir(source):
        shutil.copytree(source, destination)
        return destination
    if os.path.isfile(source):
        os.makedirs(destination)
        target = os.path.join(destination, os.path.basename(source))
        shutil.copy2(source, target)
        return target
    raise BenchmarkError("input fixture does not exist")


def execute(argv, cwd, timeout):
    """Run without a shell and deliberately create no stdout/stderr logs."""
    return subprocess.run(argv, cwd=cwd, stdin=subprocess.DEVNULL,
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                          timeout=timeout, check=False, shell=False)


def fail_record(record, status, stage, message):
    record["status"] = status
    record["error_stage"] = stage
    record["error"] = message
    record["reason"] = message
    return record


def run_one(config, case, condition, repetition, template, score_template,
            root, args, dry_run=False):
    expected = case["contract_fields"]
    record = initial_record(case, condition, repetition, expected)
    record["command_template_provided"] = template is not None
    if template is None:
        record["reason"] = "dry_run" if dry_run else "command_not_provided"
        return record
    if dry_run:
        record["reason"] = "dry_run"
        # Validate parsing/placeholders but never prepare or launch an agent.
        fill_command(template, {name: "dry-run" for name in PLACEHOLDERS})
        if score_template is not None:
            if not template_has(score_template, "score"):
                raise BenchmarkError("score command must contain {score}")
            fill_command(score_template, {name: "dry-run" for name in SCORER_PLACEHOLDERS},
                         SCORER_PLACEHOLDERS)
        return record

    case_digest = hashlib.sha256(case["case_id"].encode("utf-8")).hexdigest()[:10]
    run_dir = os.path.join(root, "%s_%s_%s_r%d" %
                           (safe_name(case["case_id"]), case_digest,
                            condition, repetition))
    os.makedirs(run_dir)
    work = os.path.join(run_dir, "work")
    output = os.path.join(run_dir, "output")
    os.makedirs(work)
    os.makedirs(output)
    result_path = os.path.join(output, "result.json")
    record.update({"work_dir": work, "output_dir": output})
    try:
        input_path = prepare_fixture(case["input_path"], run_dir)
        skill_dir = None
        if condition == "skill":
            if not os.path.isdir(case["package_path"]):
                raise BenchmarkError("skill package is not a directory")
            skill_dir = os.path.join(work, "weekly-skill")
            shutil.copytree(case["package_path"], skill_dir)
        values = {
            "case": case["case_id"], "input": input_path, "work": work,
            "output": output, "skill": skill_dir or "",
            "package": case["package_path"], "condition": condition,
            "repetition": repetition,
        }
        argv = fill_command(template, values)
    except (BenchmarkError, OSError, shutil.Error) as exc:
        return fail_record(record, "execution_failed", "preparation",
                           "could not prepare isolated run (%s)" % type(exc).__name__)
    record.update({"input": input_path, "skill_dir": skill_dir})

    record["started_at"] = utc_now()
    record["command_attempted"] = True
    started = time.perf_counter()
    try:
        completed = execute(argv, work, args.timeout)
        record["command_executed"] = True
        record["exit_code"] = completed.returncode
    except FileNotFoundError:
        record["time_seconds"] = time.perf_counter() - started
        return fail_record(record, "model_unavailable", "command_start",
                           "command executable was not found")
    except subprocess.TimeoutExpired:
        record["command_executed"] = True
        record["time_seconds"] = time.perf_counter() - started
        try:
            record["artifacts"] = collect_artifacts(output)
        except OSError:
            pass
        return fail_record(record, "execution_failed", "command", "command timed out")
    except OSError as exc:
        record["time_seconds"] = time.perf_counter() - started
        return fail_record(record, "execution_failed", "command_start",
                           "command could not start (%s)" % type(exc).__name__)
    record["time_seconds"] = time.perf_counter() - started
    try:
        record["artifacts"] = collect_artifacts(output)
        result_meta, result_error = inspect_result(result_path)
        record["result_json"] = result_meta
        if result_meta["valid"]:
            record["contract_coverage"] = coverage(result_meta["data"], expected)
    except OSError as exc:
        return fail_record(record, "execution_failed", "result_inspection",
                           "could not inspect command output (%s)" % type(exc).__name__)
    if completed.returncode != 0:
        return fail_record(record, "execution_failed", "command",
                           "agent command exited non-zero")
    if result_error:
        return fail_record(record, "execution_failed", "result_json", result_error)

    score_started = time.perf_counter()
    if score_template is None:
        try:
            record["score"] = reference_score(result_meta["data"],
                                               case["reference_metrics"], config, case, args)
        except (BenchmarkError, TypeError, ValueError) as exc:
            record["scoring_time_seconds"] = time.perf_counter() - score_started
            return fail_record(record, "execution_failed", "scoring",
                               "reference scoring failed (%s)" % type(exc).__name__)
    else:
        try:
            if not template_has(score_template, "score"):
                raise BenchmarkError("score command must contain {score}")
            reference_path = os.path.join(run_dir, "reference.json")
            score_path = os.path.join(run_dir, "score.json")
            write_json(reference_path, case["reference_metrics"])
            score_values = dict(values)
            score_values.update({"result": result_path, "reference": reference_path,
                                 "score": score_path})
            score_argv = fill_command(score_template, score_values, SCORER_PLACEHOLDERS)
            record["scorer_command_attempted"] = True
            scored = execute(score_argv, work, args.timeout)
            record["scorer_command_executed"] = True
            record["scorer_exit_code"] = scored.returncode
            if scored.returncode != 0:
                raise BenchmarkError("scorer exited non-zero")
            score_data = load_json(score_path)
            if not isinstance(score_data, dict):
                raise BenchmarkError("scorer output must be a JSON object")
            record["score"] = score_data
        except FileNotFoundError:
            record["scoring_time_seconds"] = time.perf_counter() - score_started
            return fail_record(record, "model_unavailable", "scoring_start",
                               "scorer executable was not found")
        except subprocess.TimeoutExpired:
            record["scorer_command_executed"] = True
            record["scoring_time_seconds"] = time.perf_counter() - score_started
            return fail_record(record, "execution_failed", "scoring", "scorer timed out")
        except OSError as exc:
            record["scoring_time_seconds"] = time.perf_counter() - score_started
            return fail_record(record, "execution_failed", "scoring_start",
                               "scorer could not start (%s)" % type(exc).__name__)
        except (BenchmarkError, TypeError, ValueError) as exc:
            record["scoring_time_seconds"] = time.perf_counter() - score_started
            return fail_record(record, "execution_failed", "scoring",
                               "external scoring failed (%s)" % type(exc).__name__)
    record["scoring_time_seconds"] = time.perf_counter() - score_started
    record["status"] = "scored"
    record["reason"] = None
    return record


def comparisons_for(runs, repetitions):
    by_key = {(r["condition"], r["repetition"]): r for r in runs}
    comparisons = []
    for repetition in range(1, repetitions + 1):
        baseline = by_key.get(("baseline", repetition))
        skill = by_key.get(("skill", repetition))
        if not baseline or not skill:
            continue
        # Both real agent commands must have run and both scorers must succeed.
        if not (baseline["command_executed"] and skill["command_executed"]):
            continue
        if baseline["status"] != "scored" or skill["status"] != "scored":
            continue
        base_values = metric_values(baseline["score"])
        skill_values = metric_values(skill["score"])
        for metric in sorted(set(base_values) & set(skill_values)):
            base = base_values[metric]
            skilled = skill_values[metric]
            if is_number(base) and is_number(skilled):
                comparisons.append({
                    "repetition": repetition, "metric": metric,
                    "baseline": base, "skill": skilled,
                    "delta_skill_minus_baseline": finite_difference(skilled, base),
                })
    return comparisons


def run_benchmark(config, benchmark_path, args):
    base = os.path.dirname(os.path.abspath(benchmark_path))
    cases = normalize_cases(config, base)
    repetitions = args.repetitions
    if repetitions is None:
        repetitions = config.get("repetitions", 3)
    if isinstance(repetitions, bool) or not isinstance(repetitions, int) \
            or not 1 <= repetitions <= 3:
        raise BenchmarkError("repetitions must be an integer from 1 to 3")
    cli_commands = {"baseline": args.baseline_command, "skill": args.skill_command}
    case_commands = []
    for case in cases:
        commands = {condition: select_command(config, case, condition, cli_commands)
                    for condition in CONDITIONS}
        scorer = select_score_command(config, case, args.score_command)
        case_commands.append((commands, scorer))

    report = {
        "schema_version": SCHEMA_VERSION,
        "created_at": utc_now(),
        "mode": "dry_run" if args.dry_run else "run",
        "benchmark_path": os.path.abspath(benchmark_path),
        "repetitions": repetitions,
        "scientific_quality_assessed": False,
        "score_meaning": "User scorer output or reference-field agreement only; not model quality.",
        "delta_definition": "skill minus baseline for common numeric scored metrics; no improvement direction inferred.",
        "work_retained": bool(args.keep_work and not args.dry_run),
        "cases": [],
    }
    work_parent = (resolve_from(os.getcwd(), args.work_root)
                   if args.work_root else None)
    if work_parent and not args.dry_run:
        os.makedirs(work_parent, exist_ok=True)
    work_root = None if args.dry_run else tempfile.mkdtemp(
        prefix="model_benchmark_", dir=work_parent)
    try:
        for case, (commands, scorer) in zip(cases, case_commands):
            runs = []
            for condition in CONDITIONS:
                for repetition in range(1, repetitions + 1):
                    runs.append(run_one(config, case, condition, repetition,
                                        commands[condition], scorer, work_root, args,
                                        dry_run=args.dry_run))
            report["cases"].append({
                "case_id": case["case_id"],
                "package": case["package"],
                "runs": runs,
                "comparisons": comparisons_for(runs, repetitions),
            })
    finally:
        if work_root and not args.keep_work:
            shutil.rmtree(work_root, ignore_errors=True)
    all_runs = [run for case in report["cases"] for run in case["runs"]]
    counts = {status: 0 for status in STATUSES}
    for run in all_runs:
        counts[run["status"]] += 1
    report["summary"] = {
        "run_count": len(all_runs),
        "command_executed_count": sum(bool(r["command_executed"]) for r in all_runs),
        "status_counts": counts,
        "all_runs_scored": bool(all_runs) and all(r["status"] == "scored" for r in all_runs),
    }
    return sanitize(report)


def nonnegative(value):
    try:
        number = float(value)
    except ValueError:
        raise argparse.ArgumentTypeError("must be a number")
    if not math.isfinite(number) or number < 0:
        raise argparse.ArgumentTypeError("must be finite and non-negative")
    return number


def positive(value):
    number = nonnegative(value)
    if number <= 0:
        raise argparse.ArgumentTypeError("must be greater than zero")
    return number


def repetition_arg(value):
    try:
        number = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError("must be an integer from 1 to 3")
    if str(value).strip() != str(number) or not 1 <= number <= 3:
        raise argparse.ArgumentTypeError("must be an integer from 1 to 3")
    return number


def build_parser():
    epilog = r"""
Benchmark schema (paths are relative to the benchmark JSON):
  {"cases": [{"case_id": "c1", "package": "./skill-package",
    "input": "./fixture", "reference_metrics": {"value": 4},
    "contract_fields": ["value"]}],
   "baseline_command": ["agent", "--out", "{output}"],
   "skill_command": ["agent", "--skill", "{skill}", "--out", "{output}"]}
A single case object is also accepted. Commands may be argv arrays (recommended
on Windows) or strings. Per-case command/commands and baseline_command/
skill_command override top-level forms; CLI commands override both. There is no
built-in agent command. Missing commands produce not_run and a non-zero exit.

Agent placeholders: {case} {input} {work} {output} {skill} {package}
  {condition} {repetition}. Each skill run copies package to work/weekly-skill;
  {skill} is empty for baseline. The agent must write output/result.json.
Built-in scoring compares top-level result fields to reference_metrics. Numeric
fields use abs/rel tolerances; other fields use exact JSON equality. Configure
scoring: {"abs_tol": 0, "rel_tol": 0, "field_tolerances":
  {"value": {"abs_tol": 1, "rel_tol": 0}}}.
--score-command runs a user scorer after a successful agent run. It additionally
supports {result}, {reference}, and required {score}; it must write a JSON object
to {score}. Numeric values in its values/metrics object enable per-repetition
skill-minus-baseline deltas. No composite scientific score is invented.

Agent/scorer stdout and stderr are discarded, commands are omitted from reports,
and credential-like fields/text are redacted. Temporary work is removed unless
--keep-work is supplied. A reference mismatch is still a completed scored run;
agent, result, scorer, or availability failures make the CLI exit non-zero.
"""
    parser = argparse.ArgumentParser(
        description="Isolated external-agent benchmark with honest execution states.",
        epilog=epilog, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("benchmark", help="benchmark JSON path")
    parser.add_argument("--baseline-command", help="explicit baseline command template")
    parser.add_argument("--skill-command", help="explicit skill command template")
    parser.add_argument("--score-command", help="explicit Python/other scorer command template")
    parser.add_argument("--repetitions", type=repetition_arg, default=None,
                        help="runs per condition, 1-3 (default: JSON value or 3)")
    parser.add_argument("--timeout", type=positive, default=600.0,
                        help="per-command timeout seconds (default: 600)")
    parser.add_argument("--abs-tol", type=nonnegative, default=None,
                        help="built-in numeric absolute tolerance override")
    parser.add_argument("--rel-tol", type=nonnegative, default=None,
                        help="built-in numeric relative tolerance override")
    parser.add_argument("--dry-run", action="store_true",
                        help="validate and report not_run without creating/running agents")
    parser.add_argument("--work-root", help="parent for isolated temporary directories")
    parser.add_argument("--keep-work", action="store_true",
                        help="retain run directories for inspection")
    parser.add_argument("-o", "--output", help="also write the report JSON to this path")
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        benchmark_path = resolve_from(os.getcwd(), args.benchmark)
        config = load_json(benchmark_path)
        report = run_benchmark(config, benchmark_path, args)
        text = json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
        if args.output:
            output_path = resolve_from(os.getcwd(), args.output)
            with open(output_path, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(text)
        sys.stdout.write(text)
        if args.dry_run:
            return 0
        return 0 if report["summary"]["all_runs_scored"] else 1
    except BenchmarkError as exc:
        error = sanitize({"schema_version": SCHEMA_VERSION,
                          "status": "execution_failed", "error": str(exc)})
        sys.stdout.write(json.dumps(error, ensure_ascii=False, indent=2,
                                    allow_nan=False) + "\n")
        return 2
    except (OSError, ValueError, TypeError) as exc:
        error = {"schema_version": SCHEMA_VERSION, "status": "execution_failed",
                 "error": "framework operation failed (%s)" % type(exc).__name__}
        sys.stdout.write(json.dumps(error, ensure_ascii=False, indent=2,
                                    allow_nan=False) + "\n")
        return 2
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
