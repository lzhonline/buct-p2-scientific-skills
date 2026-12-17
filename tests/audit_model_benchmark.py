#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Black-box audit of model_benchmark.py using real local mock subprocesses.

Every generated model/scorer result is provenance-tagged mock/framework_fixture.
These tests exercise framework behavior only and make no model-quality claim.
"""
import json
import math
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import textwrap

sys.dont_write_bytecode = True
MODEL = Path(__file__).resolve().with_name("model_benchmark.py")
PYTHON = str(Path(sys.executable).resolve())
PROVENANCE = "mock/framework_fixture"


def check(condition, message):
    if not condition:
        raise AssertionError(message)


def reject_constant(text):
    raise ValueError("non-finite JSON constant: " + text)


def assert_finite(value, path="report"):
    if isinstance(value, float):
        check(math.isfinite(value), "non-finite number at " + path)
    elif isinstance(value, dict):
        for key, item in value.items():
            assert_finite(item, path + "." + str(key))
    elif isinstance(value, list):
        for index, item in enumerate(value):
            assert_finite(item, path + "[%d]" % index)


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, allow_nan=False) + "\n",
                    encoding="utf-8")


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"), parse_constant=reject_constant)


def command_string(argv):
    return subprocess.list2cmdline(argv) if os.name == "nt" else shlex.join(argv)


def invoke(benchmark, cwd, *extra):
    completed = subprocess.run(
        [PYTHON, "-B", "-X", "utf8", str(MODEL), str(benchmark), *extra],
        cwd=str(cwd), stdin=subprocess.DEVNULL, capture_output=True,
        text=True, encoding="utf-8", timeout=120, check=False, shell=False)
    try:
        report = json.loads(completed.stdout, parse_constant=reject_constant)
    except (ValueError, TypeError) as exc:
        raise AssertionError("CLI did not emit finite JSON; rc=%s stdout=%r stderr=%r" %
                             (completed.returncode, completed.stdout, completed.stderr)) from exc
    assert_finite(report)
    return completed, report


def base_config(commands=None, scorer=None):
    config = {
        "repetitions": 1,
        "cases": [{
            "case_id": "fixture-{condition}",
            "package": "skill package",
            "input": "input/fixture.txt",
            "reference_metrics": {"value": 10.0, "tolerant": 1.0,
                                  "category": "fixture"},
            "contract_fields": ["value", "tolerant", "category", "provenance"],
        }],
        "scoring": {"abs_tol": 0.0, "rel_tol": 0.0,
                    "field_tolerances": {"tolerant": {"abs_tol": 0.01}}},
    }
    if commands:
        config.update(commands)
    if scorer is not None:
        config["score_command"] = scorer
    return config


def agent_command(agent, mode="success", condition_placeholder=True):
    return [
        PYTHON, "-B", str(agent), "--mode", mode,
        "--case", "{case}", "--input", "{input}", "--work", "{work}",
        "--output", "{output}", "--skill", "{skill}",
        "--condition", "{condition}", "--repetition", "{repetition}",
    ]


def scorer_command(scorer, mode="success"):
    return [PYTHON, "-B", str(scorer), "--mode", mode,
            "--result", "{result}", "--reference", "{reference}",
            "--score", "{score}"]


def run_and_get(config_path, launch, expected_rc, *extra):
    completed, report = invoke(config_path, launch, *extra)
    check(completed.returncode == expected_rc,
          "unexpected CLI rc=%s, expected %s: %s" %
          (completed.returncode, expected_rc, completed.stdout))
    return report


def only_run(report, condition="baseline"):
    runs = report["cases"][0]["runs"]
    selected = [run for run in runs if run["condition"] == condition]
    check(len(selected) == 1, "expected one %s run" % condition)
    return selected[0]


def make_mock_programs(root):
    agent = root / "mock agent.py"
    scorer = root / "mock scorer.py"
    agent.write_text(textwrap.dedent(r"""
        import argparse
        import json
        import os
        from pathlib import Path
        import sys

        parser = argparse.ArgumentParser()
        parser.add_argument("--mode", required=True)
        parser.add_argument("--case", required=True)
        parser.add_argument("--input", required=True)
        parser.add_argument("--work", required=True)
        parser.add_argument("--output", required=True)
        parser.add_argument("--skill", required=True)
        parser.add_argument("--condition", required=True)
        parser.add_argument("--repetition", required=True, type=int)
        parser.add_argument("--api-key", default="")
        parser.add_argument("--access-token", default="")
        parser.add_argument("--note", default="ordinary fixture text")
        args = parser.parse_args()
        output = Path(args.output).resolve()
        output.mkdir(parents=True, exist_ok=True)
        evidence = {
            "pid": os.getpid(), "cwd": os.getcwd(), "case": args.case,
            "input": str(Path(args.input).resolve()),
            "work": str(Path(args.work).resolve()), "output": str(output),
            "condition": args.condition, "repetition": args.repetition,
            "package_file": bool(args.skill and
                                 (Path(args.skill) / "SKILL.md").is_file()),
        }
        (output / "invocation.json").write_text(
            json.dumps(evidence), encoding="utf-8")
        if args.mode == "nonfinite":
            (output / "result.json").write_text(
                '{"value": NaN, "provenance": "mock/framework_fixture"}\n',
                encoding="utf-8")
            raise SystemExit(0)
        result = {
            "value": 10.0 if args.condition == "baseline" else 12.0,
            "tolerant": 1.005,
            "category": "fixture",
            "provenance": "mock/framework_fixture",
            "observed_case": args.case,
            "input_text": Path(args.input).read_text(encoding="utf-8"),
            "execution_evidence": evidence,
            "note": args.note,
            "api_key": args.api_key,
            "clientSecret": "camel-client-secret",
            "nested": {"access-token": args.access_token},
        }
        (output / "result.json").write_text(
            json.dumps(result, allow_nan=False) + "\n", encoding="utf-8")
        raise SystemExit(7 if args.mode == "agent_fail" else 0)
    """).lstrip(), encoding="utf-8")
    scorer.write_text(textwrap.dedent(r"""
        import argparse
        import json
        from pathlib import Path
        import sys

        parser = argparse.ArgumentParser()
        parser.add_argument("--mode", required=True)
        parser.add_argument("--result", required=True)
        parser.add_argument("--reference", required=True)
        parser.add_argument("--score", required=True)
        args = parser.parse_args()
        result = json.loads(Path(args.result).read_text(encoding="utf-8"))
        json.loads(Path(args.reference).read_text(encoding="utf-8"))
        score = Path(args.score)
        if args.mode == "nonfinite":
            score.write_text('{"values": {"value": Infinity},'
                             ' "provenance": "mock/framework_fixture"}\n',
                             encoding="utf-8")
            raise SystemExit(0)
        score.write_text(json.dumps({
            "values": {"value": result["value"]},
            "provenance": "mock/framework_fixture",
        }) + "\n", encoding="utf-8")
        raise SystemExit(9 if args.mode == "scorer_fail" else 0)
    """).lstrip(), encoding="utf-8")
    return agent, scorer


def audit_success(project, launch, agent):
    config_path = project / "benchmark.json"
    baseline = agent_command(agent)
    skill = agent_command(agent)
    config = base_config({"baseline_command": command_string(baseline),
                          "skill_command": skill})
    config["repetitions"] = 3
    write_json(config_path, config)
    (launch / "reports").mkdir(exist_ok=True)
    report = run_and_get(
        os.path.relpath(config_path, launch), launch, 0,
        "--work-root", "work root", "--keep-work",
        "--output", "reports/success.json")
    check(report["benchmark_path"] == str(config_path.resolve()),
          "benchmark path was not resolved from the CLI CWD")
    check(report["summary"]["run_count"] == 6, "expected six isolated runs")
    check(report["summary"]["command_executed_count"] == 6,
          "not all commands really executed")
    check(report["summary"]["all_runs_scored"], "successful fixture was not scored")
    check(not report["scientific_quality_assessed"], "fixture claimed scientific quality")
    check(read_json(launch / "reports/success.json") == report,
          "output file differs from sanitized stdout report")

    runs = report["cases"][0]["runs"]
    for condition in ("baseline", "skill"):
        selected = [run for run in runs if run["condition"] == condition]
        check([run["repetition"] for run in selected] == [1, 2, 3],
              "%s did not run exactly three times" % condition)
    work_dirs = [run["work_dir"] for run in runs]
    input_paths = [run["input"] for run in runs]
    output_dirs = [run["output_dir"] for run in runs]
    check(len(set(work_dirs)) == len(set(input_paths)) == len(set(output_dirs)) == 6,
          "run directories or copied inputs were reused")

    for run in runs:
        check(run["status"] == "scored" and run["command_attempted"] and
              run["command_executed"] and run["exit_code"] == 0,
              "incorrect real execution state")
        check(os.path.isabs(run["work_dir"]) and os.path.isabs(run["output_dir"]),
              "command paths must be absolute even with a relative work root")
        data = run["result_json"]["data"]
        evidence = data["execution_evidence"]
        check(data["provenance"] == PROVENANCE, "missing mock provenance")
        check(data["observed_case"] == "fixture-{condition}",
              "placeholder-like case data was expanded more than once")
        check(evidence["cwd"] == run["work_dir"] and
              evidence["work"] == run["work_dir"] and
              evidence["output"] == run["output_dir"] and
              evidence["input"] == run["input"],
              "mock did not execute in its reported isolated directory")
        check(data["input_text"] == "isolated fixture\n", "wrong copied input")
        expected_package = run["condition"] == "skill"
        check(evidence["package_file"] == expected_package,
              "skill package isolation/availability is wrong")
        invocation = Path(run["output_dir"]) / "invocation.json"
        check(invocation.is_file() and read_json(invocation)["pid"] == evidence["pid"],
              "missing on-disk subprocess evidence")
        check(any(item["path"] == "invocation.json" for item in run["artifacts"]),
              "subprocess artifact was not inventoried")
        metrics = run["score"]["metrics"]
        check(metrics["tolerant"]["match"] and
              abs(metrics["tolerant"]["abs_error"] - 0.005) < 1e-12,
              "per-field absolute tolerance or absolute error is wrong")
        if run["condition"] == "baseline":
            check(metrics["value"]["match"] and metrics["value"]["abs_error"] == 0.0,
                  "baseline reference scoring is wrong")
        else:
            check(not metrics["value"]["match"] and
                  metrics["value"]["abs_error"] == 2.0,
                  "skill mismatch must be scored, not hidden")

    comparisons = report["cases"][0]["comparisons"]
    deltas = {(item["repetition"], item["metric"]): item
              for item in comparisons}
    check(len(deltas) == 6, "expected real deltas for two fields and three repetitions")
    for repetition in (1, 2, 3):
        value = deltas[(repetition, "value")]
        tolerant = deltas[(repetition, "tolerant")]
        check(value["baseline"] == 10.0 and value["skill"] == 12.0 and
              value["delta_skill_minus_baseline"] == 2.0,
              "value delta is not actual skill minus baseline")
        check(tolerant["delta_skill_minus_baseline"] == 0.0,
              "tolerant-field delta is wrong")
    check("no improvement direction inferred" in report["delta_definition"],
          "fixture delta was presented as a model improvement")


def audit_failures_and_redaction(project, launch, agent, scorer):
    # A missing template is not_run; a missing executable is model_unavailable.
    config = base_config({"skill_command": [str(project / "no-such-executable")]})
    path = project / "missing.json"
    write_json(path, config)
    report = run_and_get(path, launch, 1)
    baseline = only_run(report, "baseline")
    skill = only_run(report, "skill")
    check(baseline["status"] == "not_run" and baseline["reason"] == "command_not_provided"
          and not baseline["command_attempted"] and not baseline["command_executed"],
          "missing template did not produce honest not_run")
    check(skill["status"] == "model_unavailable" and skill["command_attempted"]
          and not skill["command_executed"] and skill["error_stage"] == "command_start",
          "missing executable did not produce model_unavailable")

    # A real non-zero agent process is execution_failed, even if it wrote JSON.
    config = base_config({"baseline_command": agent_command(agent, "agent_fail")})
    path = project / "agent-failure.json"
    write_json(path, config)
    report = run_and_get(path, launch, 1)
    run = only_run(report)
    check(run["status"] == "execution_failed" and run["error_stage"] == "command"
          and run["command_executed"] and run["exit_code"] == 7
          and run["result_json"]["valid"], "agent failure state is inaccurate")

    # The agent succeeds, then a real scorer process exits nine.
    config = base_config({"baseline_command": agent_command(agent)},
                         scorer_command(scorer, "scorer_fail"))
    path = project / "scorer-failure.json"
    write_json(path, config)
    report = run_and_get(path, launch, 1)
    run = only_run(report)
    check(run["command_executed"] and run["exit_code"] == 0
          and run["scorer_command_attempted"] and run["scorer_command_executed"]
          and run["scorer_exit_code"] == 9 and run["status"] == "execution_failed"
          and run["error_stage"] == "scoring" and run["score"] is None,
          "scorer failure state is inaccurate")

    # Secrets in argv, result fields, and scoring details must not reach reports.
    api_secret = "sk-abcdefghijklmnop"
    token_secret = "token-value-123"
    password_secret = "hunter2-secret"
    bearer_secret = "Bearer abcdefghijklmnop"
    note = "password=" + password_secret + " " + bearer_secret
    command = agent_command(agent) + ["--api-key", api_secret,
                                      "--access-token", token_secret, "--note", note]
    config = base_config({"baseline_command": command,
                          "skill_command": agent_command(agent)})
    config["cases"][0]["reference_metrics"]["note"] = note
    path = project / "redaction.json"
    output = launch / "reports/redaction.json"
    write_json(path, config)
    completed, report = invoke(path, launch, "--output", str(output))
    check(completed.returncode == 0,
          "redaction fixture should otherwise succeed: " + completed.stdout)
    serialized = completed.stdout
    for secret in (api_secret, token_secret, password_secret, bearer_secret, "camel-client-secret"):
        check(secret not in serialized, "secret leaked into stdout: " + secret)
        check(secret not in output.read_text(encoding="utf-8"),
              "secret leaked into output report")
    run = only_run(report)
    check(run["result_json"]["data"]["api_key"] == "<redacted>"
          and run["result_json"]["data"]["clientSecret"] == "<redacted>"
          and run["result_json"]["data"]["nested"]["access-token"] == "<redacted>"
          and "<redacted>" in run["score"]["metrics"]["note"]["actual"],
          "secret values were not explicitly redacted")

    # Non-finite agent JSON and scorer JSON fail honestly; reports stay finite.
    config = base_config({"baseline_command": agent_command(agent, "nonfinite")})
    path = project / "nonfinite-agent.json"
    write_json(path, config)
    report = run_and_get(path, launch, 1)
    run = only_run(report)
    check(run["status"] == "execution_failed" and run["error_stage"] == "result_json"
          and not run["result_json"]["valid"], "NaN result was accepted")

    config = base_config({"baseline_command": agent_command(agent)},
                         scorer_command(scorer, "nonfinite"))
    path = project / "nonfinite-scorer.json"
    write_json(path, config)
    report = run_and_get(path, launch, 1)
    run = only_run(report)
    check(run["status"] == "execution_failed" and run["error_stage"] == "scoring",
          "Infinity scorer output was accepted")

    # Invalid non-finite input JSON is a CLI error and still emits finite JSON.
    path = project / "nonfinite-config.json"
    path.write_text(json.dumps(base_config({"baseline_command": agent_command(agent)}))
                    .replace('"value": 10.0', '"value": NaN'), encoding="utf-8")
    completed, report = invoke(path, launch)
    check(completed.returncode != 0 and report["status"] == "execution_failed",
          "non-finite config did not fail non-zero")

    # Unknown placeholders fail before launch; dry-run creates no work root.
    config = base_config({"baseline_command": [PYTHON, "{unknown_placeholder}"],
                          "skill_command": agent_command(agent)})
    path = project / "unknown-placeholder.json"
    write_json(path, config)
    dry_root = launch / "dry-run-must-not-exist"
    completed, report = invoke(path, launch, "--dry-run", "--work-root", str(dry_root))
    check(completed.returncode != 0 and "unknown command placeholder" in report["error"]
          and not dry_root.exists(), "unsafe/unknown template was not rejected early")


def main():
    check(MODEL.is_file(), "model_benchmark.py is missing")
    help_result = subprocess.run([PYTHON, "-B", "-X", "utf8", str(MODEL), "--help"],
                                 stdin=subprocess.DEVNULL, capture_output=True,
                                 text=True, encoding="utf-8", timeout=30, check=False)
    check(help_result.returncode == 0 and "usage:" in help_result.stdout,
          "CLI --help failed")
    with tempfile.TemporaryDirectory(prefix="model benchmark audit ") as temporary:
        root = Path(temporary).resolve()
        project = root / "project"
        launch = root / "launch"
        (project / "input").mkdir(parents=True)
        (project / "skill package").mkdir()
        launch.mkdir()
        (project / "input/fixture.txt").write_text("isolated fixture\n", encoding="utf-8")
        (project / "skill package/SKILL.md").write_text("fixture skill\n", encoding="utf-8")
        agent, scorer = make_mock_programs(root)
        audit_success(project, launch, agent)
        audit_failures_and_redaction(project, launch, agent, scorer)
    print("PASS audit_model_benchmark: real baseline/skill x3, scoring/deltas, "
          "failure states, redaction, finite JSON, paths/templates, CLI. "
          "All simulations are mock/framework_fixture; no model-gain claim.")


if __name__ == "__main__":
    main()
