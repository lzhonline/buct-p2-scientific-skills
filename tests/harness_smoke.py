#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Isolated end-to-end synthetic smoke harness for all ten official packages.

Run from any directory:
    python -B tests/harness_smoke.py [--slides-python PATH]

This is deliberately NOT a set of formal answers.  Every case is built in a new
TemporaryDirectory, and every package is copied to that case's
``skills/weekly-skill`` before any script is invoked.  Original submissions and
``demo_outputs`` are never executed or written.  The only repository inputs used
are synthetic CSV/PPTX fixtures under ``tests/demo_cases``.

For every case the harness executes the real CLI sequence
``finalize_result --init -> package CLI -> finalize_result --bundle ->
verify_contract``.  It checks the initial explicit-null fallback, final contract
mapping, case id, verbatim output contract, reasonable status, and real non-empty
artifact files.  PPT rendering is intentionally skipped to keep the suite fast;
PPT results therefore remain ``partial`` even when a renderer is installed.
G04 SVG verification is not skipped: installed Microsoft Edge is required. The
harness also serves a loopback request recorder while measuring a hostile SVG,
requiring zero onload/external-image/CSS requests, removed local-file images and
successful sanitized text measurement.
"""
from __future__ import annotations

import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import importlib.util
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback


ROOT = Path(__file__).resolve().parents[1]
SUBMISSIONS = ROOT / "submissions"
DEMO_SLIDES = ROOT / "tests" / "demo_cases" / "slides" / "input"
LOCAL_DSH_PYTHON = Path(
    r"D:\dsh\resources\runtime\primary-runtime\dependencies\python\python.exe"
)
PACKAGES = (
    "agent-6aefb2fd",
    "challenge-a0e888fa",
    "challenge-c0e1e220",
    "challenge-9562cc8d",
    "challenge-c6011c12",
    "challenge-f2630d48",
    "challenge-aa714625",
    "ppt-6ad93034",
    "ppt-710fbc72",
    "ppt-c7b80f0d",
)


class SmokeFailure(RuntimeError):
    """A semantic or subprocess smoke-check failure."""


def require(condition, message):
    if not condition:
        raise SmokeFailure(message)


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        json.dump(value, handle, ensure_ascii=False, indent=2, allow_nan=False)
        handle.write("\n")


def read_json(path):
    with Path(path).open("r", encoding="utf-8-sig") as handle:
        return json.load(handle)


def write_text(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def output_tail(value, limit=8):
    lines = [line for line in (value or "").splitlines() if line.strip()]
    return lines[-limit:]


def choose_slides_python(explicit):
    """Use the requested interpreter, current python-pptx, or the local DSH one."""
    explicit = explicit or os.environ.get("BUCT_SLIDES_PYTHON")
    if explicit:
        candidate = Path(explicit).expanduser().resolve()
        require(candidate.is_file(), "--slides-python does not exist: %s" % candidate)
        probe = subprocess.run(
            [str(candidate), "-B", "-c", "import pptx, PIL; print('python-pptx OK')"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=20,
        )
        require(
            probe.returncode == 0,
            "--slides-python lacks python-pptx/Pillow: %s"
            % "\n".join(output_tail(probe.stdout + "\n" + probe.stderr)),
        )
        return str(candidate)
    if importlib.util.find_spec("pptx") is not None:
        return sys.executable
    if LOCAL_DSH_PYTHON.is_file():
        return str(LOCAL_DSH_PYTHON)
    raise SmokeFailure(
        "python-pptx is unavailable; pass --slides-python with python-pptx and Pillow"
    )


class SyntheticCase:
    """One disposable case, including its private copy of one official package."""

    def __init__(self, package, fields, slides_python, deadline, extra_case=None):
        self.package = package
        self.fields = list(fields)
        self.slides_python = slides_python
        self.deadline = deadline
        self.commands = []
        self._temp = tempfile.TemporaryDirectory(
            prefix="buct-harness-%s-" % package, ignore_cleanup_errors=True
        )
        self.root = Path(self._temp.name).resolve()
        self.input = self.root / "input"
        self.work = self.root / "app" / "work"
        self.output = self.root / "app" / "output"
        for directory in (self.input, self.work, self.output):
            directory.mkdir(parents=True, exist_ok=True)
        self.skill = self.root / "skills" / "weekly-skill"
        source = SUBMISSIONS / package
        require(source.is_dir(), "official package not found: %s" % source)
        shutil.copytree(
            source,
            self.skill,
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        )
        self.case_id = "smoke-%s" % package
        self.contract = {
            "fields": {
                name: {"type": kind, "description": "synthetic smoke field"}
                for name, kind in self.fields
            }
        }
        self.case = {"case_id": self.case_id}
        if extra_case:
            self.case.update(extra_case)
        self.case["output_contract"] = self.contract
        self.case_path = self.input / "case.json"
        write_json(self.case_path, self.case)
        write_text(
            self.input / "task.md",
            "# Synthetic harness smoke case\n\n"
            "This is an isolated structural fixture, not an official answer or "
            "scientific finding. Methods p.1 describes only this synthetic setup.\n",
        )
        self.init_summary = None

    def close(self):
        self._temp.cleanup()

    def script(self, name):
        path = (self.skill / "scripts" / name).resolve()
        require(path.is_file(), "copied package script missing: %s" % path)
        require(
            os.path.commonpath([str(self.skill.resolve()), str(path)])
            == str(self.skill.resolve()),
            "refusing to execute a script outside temporary weekly-skill",
        )
        return path

    def display_command(self, argv):
        text = [str(part) for part in argv]
        prefix = str(self.root)
        return [part.replace(prefix, "<case>") for part in text]

    def run(self, label, script_name, arguments, slides=False, expected_exit=0):
        script = self.script(script_name)
        python_exe = self.slides_python if slides else sys.executable
        argv = [python_exe, "-B", str(script)] + [str(arg) for arg in arguments]
        remaining = self.deadline - time.monotonic()
        require(remaining > 0, "global 225-second smoke budget exhausted at %s" % label)
        env = os.environ.copy()
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env["MPLCONFIGDIR"] = str(self.work / "matplotlib-config")
        started = time.monotonic()
        record = {
            "label": label,
            "command": shlex.join(self.display_command(argv)),
        }
        try:
            proc = subprocess.run(
                argv,
                cwd=str(self.root),
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=max(1.0, min(40.0, remaining)),
            )
        except subprocess.TimeoutExpired as exc:
            record["seconds"] = round(time.monotonic() - started, 3)
            record["exit"] = None
            record["stdout_tail"] = output_tail(exc.stdout)
            record["stderr_tail"] = output_tail(exc.stderr)
            self.commands.append(record)
            raise SmokeFailure("%s timed out" % label) from exc
        record["seconds"] = round(time.monotonic() - started, 3)
        record["exit"] = proc.returncode
        self.commands.append(record)
        if expected_exit is not None and proc.returncode != expected_exit:
            record["stdout_tail"] = output_tail(proc.stdout)
            record["stderr_tail"] = output_tail(proc.stderr)
            raise SmokeFailure(
                "%s exited %d; command=%s; stdout=%s; stderr=%s"
                % (
                    label,
                    proc.returncode,
                    record["command"],
                    output_tail(proc.stdout),
                    output_tail(proc.stderr),
                )
            )
        return proc

    def initialize(self, slides=False):
        self.run(
            "contract:init",
            "finalize_result.py",
            ["--case", self.case_path, "--out", self.output, "--init"],
            slides=slides,
        )
        initial = read_json(self.output / "result.json")
        expected = [name for name, _kind in self.fields]
        require(initial.get("case_id") == self.case_id, "init case_id mismatch")
        require(initial.get("status") == "partial", "init must be honest partial")
        require(initial.get("output_contract") == self.contract, "init contract changed")
        coverage = initial.get("contract_coverage") or {}
        require(coverage.get("fields_unmapped") == expected, "init null fallback coverage mismatch")
        require(coverage.get("fields_filled") == [], "init unexpectedly filled a field")
        for field in expected:
            require(field in initial, "init missing contract field %s" % field)
            require(initial[field] is None, "init field %s was not explicit null" % field)
        require(initial.get("artifacts") == [], "init must not invent artifacts")
        self.init_summary = {
            "status": initial["status"],
            "explicit_null_fields": expected,
            "verified": True,
        }
        return initial

    def finalize(
        self,
        *,
        status,
        results,
        overrides,
        artifacts,
        sources=None,
        uncertainty=None,
        slides=False,
    ):
        require(artifacts, "final smoke result must list real artifacts")
        require("summary" in overrides, "every synthetic contract must map summary")
        bundle = {
            "status": status,
            "results": results,
            "sources": sources
            or [{"file": "case.json", "locator": "input/case.json"}],
            "uncertainty": uncertainty
            or ["Synthetic smoke simulation only; not a formal answer or scientific claim."],
            "change_records": [
                {
                    "action": "synthetic_smoke",
                    "detail": "Executed the isolated copied package CLI and mapped actual outputs.",
                }
            ],
            "artifacts": artifacts,
            "overrides": overrides,
        }
        bundle_path = self.work / "results_bundle.json"
        write_json(bundle_path, bundle)
        self.run(
            "contract:bundle",
            "finalize_result.py",
            ["--case", self.case_path, "--out", self.output, "--bundle", bundle_path],
            slides=slides,
        )
        result_path = self.output / "result.json"
        self.run(
            "contract:verify",
            "verify_contract.py",
            [
                "--case",
                self.case_path,
                "--result",
                result_path,
                "--out-dir",
                self.output,
            ],
            slides=slides,
        )
        final = read_json(result_path)
        expected = [name for name, _kind in self.fields]
        require(final.get("case_id") == self.case_id, "final case_id mismatch")
        require(final.get("status") == status, "final status mismatch")
        require(final.get("output_contract") == self.contract, "final contract changed")
        coverage = final.get("contract_coverage") or {}
        require(not coverage.get("fields_unmapped"), "final fields remained unmapped")
        require(set(coverage.get("fields_filled") or []) == set(expected), "final mapping incomplete")
        for field in expected:
            require(field in final, "final missing contract field %s" % field)
            require(final[field] is not None, "final field %s is null" % field)
        require(final.get("summary") == overrides["summary"], "summary override not mapped")
        output_root = self.output.resolve()
        for item in final.get("artifacts") or []:
            relative = item.get("path") if isinstance(item, dict) else item
            require(isinstance(relative, str) and relative, "invalid artifact entry")
            full = (output_root / relative).resolve()
            require(
                os.path.commonpath([str(output_root), str(full)]) == str(output_root),
                "artifact escapes output: %s" % relative,
            )
            require(full.is_file(), "artifact is not a real file: %s" % relative)
            require(full.stat().st_size > 0, "artifact is empty: %s" % relative)
        return {
            "status": status,
            "mapped_fields": expected,
            "artifacts": list(final.get("artifacts") or []),
            "verify_contract": "passed",
        }


def case_agent(ctx):
    write_text(
        ctx.input / "synthetic.csv",
        "group,value,score\n"
        "A,1,2\nA,2,4\nA,3,6\nA,4,8\n"
        "B,3,3\nB,4,5\nB,5,7\nB,6,9\n",
    )
    overrides = {
        "summary": "Synthetic eight-row analysis completed; values are fixtures only.",
        "n_rows": 8,
        "report": "report.md",
        "analysis_status": "success",
    }
    write_json(ctx.work / "analysis_overrides.json", overrides)
    ctx.initialize()
    ctx.run(
        "analyze",
        "analyze.py",
        [
            "--input",
            ctx.input,
            "--case",
            ctx.case_path,
            "--out",
            ctx.output,
            "--work",
            ctx.work,
            "--no-figures",
            "--overrides",
            ctx.work / "analysis_overrides.json",
        ],
    )
    analysis = read_json(ctx.output / "result.json")
    require(analysis["status"] == "success", "synthetic analysis should succeed")
    require(analysis["results"]["group_tests"], "analysis produced no group test")
    final_overrides = dict(overrides, analysis_status=analysis["status"])
    return ctx.finalize(
        status="success",
        results=analysis["results"],
        overrides=final_overrides,
        artifacts=analysis["artifacts"],
        uncertainty=analysis["uncertainty"],
    )


def case_clean(ctx):
    write_text(
        ctx.input / "synthetic.csv",
        "id,conc\nA,0\nB,1\nC,NA\nC,NA\nD,2\n",
    )
    rules = {
        "columns": {
            "id": {"type": "string"},
            "conc": {
                "type": "number",
                "physical_range": [0, 10],
                "unit_conversion": {"from": "mg/L", "to": "ug/mL"},
            },
        },
        "exact_duplicates": {"action": "merge"},
    }
    write_json(ctx.work / "cleaning_rules.json", rules)
    ctx.initialize()
    cleaning_out = ctx.output / "cleaning"
    ctx.run(
        "clean_data:clean",
        "clean_data.py",
        [
            "clean",
            "--data",
            ctx.input / "synthetic.csv",
            "--rules",
            ctx.work / "cleaning_rules.json",
            "--out",
            cleaning_out,
        ],
    )
    quality = read_json(cleaning_out / "quality_report.json")
    require(quality["status"] == "success", "cleaning fixture unexpectedly partial")
    require(quality["counts"]["output_rows"] == 4, "cleaning row count mismatch")
    require(quality["counts"]["imputed_cells"] == 0, "cleaning must not impute")
    artifacts = [
        "cleaning/cleaned.csv",
        "cleaning/cleaning_log.json",
        "cleaning/quality_report.json",
        "cleaning/quality_report.md",
    ]
    return ctx.finalize(
        status="success",
        results={"cleaning_quality": quality},
        overrides={
            "summary": "Synthetic cleaning retained missing values and merged one explicit duplicate.",
            "cleaned_csv": artifacts[0],
            "output_rows": quality["counts"]["output_rows"],
            "imputed_cells": quality["counts"]["imputed_cells"],
            "quality_report": artifacts[2],
        },
        artifacts=artifacts,
        sources=[{"file": "synthetic.csv", "locator": "input/synthetic.csv"}],
    )


def case_stats(ctx):
    write_text(
        ctx.input / "synthetic.csv",
        "group,value\nA,1\nA,2\nA,3\nA,4\nB,3\nB,5\nB,7\nB,9\n",
    )
    plan = {
        "descriptive": ["value"],
        "tests": [
            {
                "name": "synthetic_welch",
                "type": "welch_t",
                "outcome": "value",
                "group": "group",
                "groups": ["A", "B"],
            }
        ],
    }
    write_json(ctx.work / "stat_plan.json", plan)
    ctx.initialize()
    stats_out = ctx.output / "statistics"
    ctx.run(
        "statcheck:run",
        "statcheck.py",
        [
            "run",
            "--data",
            ctx.input / "synthetic.csv",
            "--plan",
            ctx.work / "stat_plan.json",
            "--out",
            stats_out,
        ],
    )
    statistics = read_json(stats_out / "statistics.json")
    require(statistics["status"] == "success", "statistics fixture unexpectedly partial")
    test = statistics["tests"][0]
    require(test["p_value"] is not None, "Welch p value was not computed")
    return ctx.finalize(
        status="success",
        results={"statistics_result": statistics},
        overrides={
            "summary": "Synthetic Welch analysis completed; no scientific interpretation is claimed.",
            "p_value": test["p_value"],
            "effect_size": test["hedges_g"],
            "statistics": "statistics/statistics.json",
            "report": "statistics/report.md",
        },
        artifacts=["statistics/statistics.json", "statistics/report.md"],
        sources=statistics["sources"],
        uncertainty=statistics["warnings"],
    )


def case_figure(ctx):
    write_text(
        ctx.input / "synthetic.csv",
        "group,value\nA,1\nA,2\nA,3\nB,3\nB,4\nB,5\n",
    )
    spec = {
        "name": "synthetic_bar",
        "chart": "bar",
        "title": "Synthetic response by group",
        "x": {"column": "group", "label": "Group"},
        "y": [{"column": "value", "label": "Response", "unit": "a.u."}],
        "aggregate": "mean",
        "error": "sd",
        "style": {"font_size": 9, "figsize": [3.2, 2.4]},
    }
    write_json(ctx.work / "figure_spec.json", spec)
    ctx.initialize()
    ctx.run(
        "figtool:plot",
        "figtool.py",
        [
            "plot",
            "--data",
            ctx.input / "synthetic.csv",
            "--spec",
            ctx.work / "figure_spec.json",
            "--out",
            ctx.output,
            "--formats",
            "svg",
        ],
    )
    manifest_path = ctx.output / "figures" / "synthetic_bar.manifest.json"
    manifest = read_json(manifest_path)
    require(manifest["validation"]["ok"], "figure manifest validation failed")
    require(manifest["formats"].get("svg") == "figures/synthetic_bar.svg", "SVG mapping missing")
    return ctx.finalize(
        status="success",
        results={"figure_manifest": manifest},
        overrides={
            "summary": "Synthetic SVG plotted and source-value manifest validation passed.",
            "figure_svg": "figures/synthetic_bar.svg",
            "manifest": "figures/synthetic_bar.manifest.json",
            "validation": manifest["validation"],
        },
        artifacts=["figures/synthetic_bar.svg", "figures/synthetic_bar.manifest.json"],
        sources=[{"file": "synthetic.csv", "locator": "input/synthetic.csv"}],
    )


def synthetic_svg(label="Synthetic structural fixture"):
    return (
        "<svg xmlns='http://www.w3.org/2000/svg' width='320' height='120'>\n"
        "  <!-- Synthetic structural fixture only; not a real scientific figure. -->\n"
        "  <path id='fixture-mark' d='M0 0 L10 10' fill='none' stroke='#112233'/>\n"
        "  <text id='fixture-label' x='12' y='30'>%s</text>\n"
        "</svg>\n" % label
    )


def case_style(ctx):
    ctx.initialize()
    ctx.run(
        "style:init",
        "style_registry.py",
        ["init", "--case", ctx.case_path, "--work", ctx.work],
    )
    for name in ("source.svg", "asset.svg", "structural_fixture.svg"):
        write_text(ctx.work / name, synthetic_svg())
    registry_path = ctx.work / "series_style.json"
    registry = read_json(registry_path)
    registry.update(
        {
            "reference": "source.svg",
            "global": {
                "palette": {"ink": "#112233", "accent": "#AABBCC"},
                "font": {"family": "DejaVu Sans", "size_pt": 8},
                "stroke": {"color": "#112233", "width_pt": 0.7},
                "icon": {"style": "outline", "color": "#112233"},
            },
            "figures": [
                {
                    "id": "synthetic-f1",
                    "source": "source.svg",
                    "output": {"path": "structural_fixture.svg", "generated": True},
                    "orientation": "landscape",
                    "preserve_nodes": True,
                    "node_count": 1,
                    "objects": [
                        {
                            "id": "synthetic-mark",
                            "asset": "asset.svg",
                            "stage": "s1",
                            "required": True,
                            "count": 1,
                            "observed_count": 1,
                        }
                    ],
                }
            ],
            "notes": ["Synthetic structural fixture only; no visual or scientific fidelity claim."],
        }
    )
    write_json(registry_path, registry)
    ctx.run(
        "style:validate",
        "style_registry.py",
        ["validate", "--config", registry_path, "--work", ctx.work],
    )
    validation = read_json(ctx.work / "style_validation.json")
    require(validation["all_pass"], "synthetic style registry did not validate")
    shutil.copy2(registry_path, ctx.output / "series_style.json")
    shutil.copy2(ctx.work / "style_validation.json", ctx.output / "style_validation.json")
    shutil.copy2(ctx.work / "structural_fixture.svg", ctx.output / "structural_fixture.svg")
    return ctx.finalize(
        status="success",
        results={"style_validation": validation, "structural_fixture_only": True},
        overrides={
            "summary": "Style init/validate passed on an explicitly synthetic structural SVG fixture.",
            "registry": "series_style.json",
            "validation": "style_validation.json",
            "generated_svg": "structural_fixture.svg",
            "structural_fixture": True,
        },
        artifacts=["series_style.json", "style_validation.json", "structural_fixture.svg"],
        uncertainty=[
            "The SVG is only a structural fixture; no real image generation, visual fidelity, or scientific correctness is claimed."
        ],
    )


class LoopbackRequestRecorder(BaseHTTPRequestHandler):
    requests = []

    def record_request(self):
        type(self).requests.append({"method": self.command, "path": self.path})
        self.send_response(204)
        self.end_headers()

    do_GET = record_request
    do_POST = record_request
    do_PUT = record_request
    do_CONNECT = record_request

    def log_message(self, format, *args):
        pass


def exercise_real_edge_svg_security(ctx, browser, target_map):
    """Prove hostile active/resource SVG content causes zero loopback requests."""
    LoopbackRequestRecorder.requests = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), LoopbackRequestRecorder)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    port = server.server_address[1]
    base = "http://127.0.0.1:%d" % port
    local_image = ctx.work / "local-file-image.svg"
    write_text(local_image, "<svg xmlns='http://www.w3.org/2000/svg' width='4' height='4'><rect width='4' height='4'/></svg>")
    hostile_svg = ctx.work / "hostile-untrusted.svg"
    write_text(
        hostile_svg,
        "<svg xmlns='http://www.w3.org/2000/svg' width='320' height='120' viewBox='0 0 320 120' "
        "onload=\"fetch('%s/onload')\">"
        "<script>fetch('%s/script')</script>"
        "<foreignObject><body xmlns='http://www.w3.org/1999/xhtml'>"
        "<img src='%s/foreign.png' onerror=\"fetch('%s/foreign-event')\" /></body></foreignObject>"
        "<image href='%s/external.png'/><image href='%s'/>"
        "<style>@import url('%s/import.css'); text { font-size:10px; fill:url('%s/paint') }</style>"
        "<text id='title' xml:lang='en' x='12' y='30' onmouseover=\"fetch('%s/event')\">Control (n = 3)</text>"
        "<text id='axis' xml:lang='en' x='12' y='60'>H₂O at 25 °C</text></svg>"
        % (base, base, base, base, base, local_image.resolve().as_uri(), base, base, base),
    )
    map_path = ctx.work / "hostile_target_map.json"
    write_json(map_path, target_map)
    measurement_path = ctx.output / "renderer_security_measurement.json"
    try:
        ctx.run(
            "label:measure-svg-hostile-loopback",
            "labelcheck.py",
            ["measure-svg", "--svg", hostile_svg, "--map", map_path,
             "--out", measurement_path, "--browser", browser],
        )
        time.sleep(0.25)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
    requests = list(LoopbackRequestRecorder.requests)
    require(requests == [], "hostile SVG generated loopback requests: %r" % requests)
    measurement = read_json(measurement_path)
    require(measurement.get("renderer_computed") is True, "hostile sanitized SVG text was not measured")
    require(len(measurement.get("labels") or []) == len(target_map), "hostile sanitized SVG labels missing")
    require(all(item.get("width", 0) > 0 and item.get("height", 0) > 0
                for item in measurement["labels"]), "hostile sanitized SVG text bounds are empty")
    sanitization = measurement.get("sanitization") or {}
    removed = sanitization.get("removed_elements_by_tag") or {}
    require(sanitization.get("safe_dom_rebuilt") is True, "source SVG was not rebuilt into a safe DOM")
    require(removed.get("script", 0) >= 1 and removed.get("foreignObject", 0) >= 1,
            "script/foreignObject sanitization was not recorded")
    require(removed.get("image", 0) >= 2, "external and local file images were not both removed")
    require((sanitization.get("removed_attributes") or {}).get("event_on", 0) >= 2,
            "SVG on* event handlers were not removed")
    csp = measurement.get("content_security_policy") or ""
    for directive in ("default-src 'none'", "connect-src 'none'", "img-src 'none'",
                      "font-src 'none'", "media-src 'none'", "object-src 'none'", "script-src 'sha256-"):
        require(directive in csp, "strict measurement CSP missing %s" % directive)
    require(measurement.get("allow_file_access_from_files") is False,
            "file access relaxation must not be enabled")
    require("--disable-background-networking" in (measurement.get("browser_network_flags") or []),
            "background networking was not disabled")
    require(any(str(item).startswith("--host-resolver-rules=")
                for item in measurement.get("browser_network_flags") or []),
            "host resolver lockdown was not recorded")
    return {
        "real_edge": os.path.basename(browser).lower() == "msedge.exe",
        "loopback_origin": base, "loopback_requests": requests,
        "onload_fetch_requests": 0, "external_image_requests": 0,
        "local_file_images_removed": removed.get("image", 0) >= 2,
        "text_measurement_succeeded": True, "measurement_path": measurement_path.name,
        "sanitized_svg_sha256": sanitization.get("sanitized_svg_sha256"),
    }


def case_labels(ctx):
    ctx.initialize()
    plan_path = ctx.output / "label_plan.json"
    ctx.run(
        "label:plan",
        "labelcheck.py",
        ["plan", "--case", ctx.input, "--out", plan_path],
    )
    plan = read_json(plan_path)
    require(len(plan["labels"]) == 2, "label plan fixture count mismatch")
    source_svg = ctx.output / "source_fixture.svg"
    edited_svg = ctx.output / "label_fixture.svg"
    svg_template = (
        "<svg xmlns='http://www.w3.org/2000/svg' width='320' height='120' viewBox='0 0 320 120'>\n"
        "  <!-- Synthetic source/edited structural fixtures; not scientific output. -->\n"
        "  <path id='stable-mark' d='M0 0 L10 10' fill='none' stroke='#112233'/>\n"
        "  <text id='title' xml:lang='en' x='12' y='30'>%s</text>\n"
        "  <text id='axis' xml:lang='en' x='12' y='60'>%s</text>\n"
        "</svg>\n"
    )
    write_text(source_svg, svg_template % ("Control", "bad"))
    write_text(
        edited_svg,
        svg_template % (plan["labels"][0]["expected"], plan["labels"][1]["expected"]),
    )
    observed = {
        "reviewed_output": "label_fixture.svg",
        "observation_method": "agent_visual_review",
        "fixture_only": True,
        "source_svg": str(source_svg),
        "edited_svg": str(edited_svg),
        "target_element_map": {item["id"]: item["id"] for item in plan["labels"]},
        "target_element_ids": ["title", "axis"],  # Legacy compatibility; the map is mandatory for SVG.
        "labels": [
            {"id": item["id"], "text": item["expected"], "language": item["language"]}
            for item in plan["labels"]
        ],
        "extra_labels": [],
        "unrequested_languages": [],
        "layout": {
            name: {"checked": True, "issues": []}
            for name in ("line_breaks", "overlap", "occlusion", "non_target_changes")
        },
    }
    renderer_measurement_path = ctx.output / "renderer_measurement.json"
    renderer_status = "measured_and_reexecuted_by_verify_real_edge"
    # G04 SVG verification now requires a fresh real browser execution. The
    # harness deliberately requires installed Edge rather than silently skipping.
    spec = importlib.util.spec_from_file_location(
        "buct_smoke_labelcheck_%s" % ctx.package, ctx.skill / "scripts" / "labelcheck.py"
    )
    label_module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(label_module)
    edge_candidates = []
    for variable in ("PROGRAMFILES(X86)", "PROGRAMFILES", "LOCALAPPDATA"):
        root = os.environ.get(variable)
        if root:
            edge_candidates.append(Path(root) / "Microsoft" / "Edge" / "Application" / "msedge.exe")
    browser = next((str(path) for path in edge_candidates if path.is_file()), None)
    browser = browser or label_module.detect_browser()
    observed_path = ctx.output / "observed_fixture.json"
    audit_path = ctx.output / "label_audit.json"
    def partial_renderer(reason):
        # Renderer absence or execution failure must remain a partial result on
        # every platform; it is not a reason to crash the harness itself.
        observed.pop("renderer_measurement", None)
        write_json(observed_path, observed)
        ctx.run(
            "label:verify-expected-unavailable",
            "labelcheck.py",
            ["verify", "--plan", plan_path, "--observed", observed_path, "--out", audit_path],
            expected_exit=1,
        )
        audit = read_json(audit_path)
        require(not audit["pass"], "SVG verification passed without effective real rendering")
        final = ctx.finalize(
            status="partial",
            results={"label_plan": plan, "label_audit": audit, "fixture_only": True,
                     "renderer_measurement_status": reason},
            overrides={
                "summary": "Exact label structure was generated; real renderer verification was unavailable and status remains partial.",
                "plan_path": "label_plan.json", "audit_path": "label_audit.json",
                "labels_verified": 0, "reviewed_output": "label_fixture.svg",
            },
            artifacts=["label_plan.json", "label_audit.json", "source_fixture.svg",
                       "label_fixture.svg", "observed_fixture.json"],
            uncertainty=["Renderer-computed layout verification was not completed: " + reason],
        )
        final["verify_executed_by_verify"] = False
        final["real_edge_loopback_security"] = {"status": "unexecuted", "reason": reason}
        return final

    if browser is None:
        return partial_renderer("browser_unavailable")
    renderer_status = "measured_and_reexecuted_by_verify_real_browser"
    map_path = ctx.work / "renderer_target_map.json"
    write_json(map_path, observed["target_element_map"])
    measurement_run = ctx.run(
        "label:measure-svg",
        "labelcheck.py",
        ["measure-svg", "--svg", edited_svg, "--map", map_path,
         "--out", renderer_measurement_path, "--browser", browser],
        expected_exit=None,
    )
    if measurement_run.returncode != 0 or not renderer_measurement_path.is_file():
        return partial_renderer("browser_execution_failed")
    measurement = read_json(renderer_measurement_path)
    require(measurement.get("renderer_computed") is True, "real Edge measurement was not computed")
    require(measurement.get("source_sha256") == label_module.sha256_file(edited_svg),
            "renderer source SHA-256 mismatch")
    observed["renderer_measurement"] = str(renderer_measurement_path)
    renderer_security = exercise_real_edge_svg_security(ctx, browser, observed["target_element_map"])
    observed_path = ctx.output / "observed_fixture.json"
    write_json(observed_path, observed)
    audit_path = ctx.output / "label_audit.json"
    ctx.run(
        "label:verify",
        "labelcheck.py",
        ["verify", "--plan", plan_path, "--observed", observed_path, "--out", audit_path],
    )
    audit = read_json(audit_path)
    require(audit["pass"], "synthetic observed label fixture did not pass")
    fresh_renderer = next(check for check in audit["artifact_checks"]
                          if check["name"] == "renderer_measurement")
    require(fresh_renderer["pass"] and fresh_renderer["measured"].get("executed_by_verify") is True,
            "verify did not execute its own real Edge measurement")
    require(fresh_renderer["measured"].get("browser_path") == browser,
            "verify did not use the supplied real Edge browser hint")
    require(fresh_renderer["measured"].get("source_sha256") == label_module.sha256_file(edited_svg),
            "verify fresh measurement was not against current edited SVG")
    final = ctx.finalize(
        status="success",
        results={"label_plan": plan, "label_audit": audit, "fixture_only": True,
                 "renderer_measurement_status": renderer_status,
                 "real_edge_loopback_security": renderer_security},
        overrides={
            "summary": "Literal label plan and exact synthetic observed-fixture verification passed; renderer status: %s." % renderer_status,
            "plan_path": "label_plan.json",
            "audit_path": "label_audit.json",
            "labels_verified": len(plan["labels"]),
            "reviewed_output": "label_fixture.svg",
        },
        artifacts=[
            "label_plan.json",
            "label_audit.json",
            "source_fixture.svg",
            "label_fixture.svg",
            "observed_fixture.json",
            "renderer_measurement.json",
            "renderer_security_measurement.json",
        ],
        uncertainty=[
            "Both output and observed records are synthetic fixtures; the audit is not OCR, translation, or independent proof of visual truth."
        ],
    )
    final["verify_executed_by_verify"] = True
    final["real_edge_loopback_security"] = renderer_security
    return final


def case_export(ctx):
    requirements = {
        "file_name": "synthetic.pdf",
        "format": "pdf",
        "width": 2,
        "height": 1.5,
        "units": "in",
        "dpi": 72,
        "transparent": False,
    }
    requirements_path = ctx.work / "export_requirements.json"
    write_json(requirements_path, requirements)
    figure_script = ctx.work / "figure_script.py"
    write_text(
        figure_script,
        "import matplotlib.pyplot as plt\n\n"
        "def make_figure():\n"
        "    fig, ax = plt.subplots(figsize=(2, 1.5))\n"
        "    ax.plot([0, 1, 2], [0, 1, 0], color='#2255AA')\n"
        "    ax.set_xlabel('x (a.u.)')\n"
        "    ax.set_ylabel('Synthetic response')\n"
        "    return fig\n",
    )
    ctx.initialize()
    ctx.run(
        "export:three-positionals",
        "export_artwork.py",
        [requirements_path, figure_script, ctx.output],
    )
    preflight = read_json(ctx.output / "preflight.json")
    require(preflight["all_pass"], "PDF export preflight failed")
    require(preflight["output_file"], "PDF output path missing from preflight")
    shutil.copy2(requirements_path, ctx.output / "export_requirements.json")
    return ctx.finalize(
        status="success",
        results={"export_preflight": preflight, "visual_review": "not_executed"},
        overrides={
            "summary": "Synthetic make_figure PDF export and structural preflight passed.",
            "artwork": "synthetic.pdf",
            "preflight": "preflight.json",
            "output_format": "pdf",
            "visual_review": "not_executed",
        },
        artifacts=["synthetic.pdf", "preflight.json", "export_requirements.json"],
        sources=[{"file": "figure_script.py", "locator": "app/work/figure_script.py"}],
        uncertainty=[
            "Synthetic fixture only; visual review and external LibreOffice/Acrobat validation were not executed."
        ],
    )


def slide_plan(mode):
    evidence = [
        {
            "source": "task.md",
            "locator": "Methods p.1",
            "quote": "Synthetic harness fixture",
        }
    ]
    return {
        "meta": {
            "title": "Synthetic %s smoke" % mode,
            "audience": "harness",
            "duration_min": 2,
            "slide_count": 1,
            "max_slides": 1,
            "version": "v1",
        },
        "version": "v1",
        "change_records": [{"version": "v1", "detail": "synthetic initial plan"}],
        "slides": [
            {
                "id": "synthetic-slide-01",
                "type": "content",
                "layout": "Title Slide" if mode == "adapt" else "Title and Content",
                "title": "Synthetic structural smoke",
                "bullets": ["Fixture only; no scientific finding"],
                "claim": "The copied slide CLI can build or adapt a synthetic deck.",
                "sources": evidence,
                "evidence": evidence,
                "notes": "Explain only that this isolated fixture checks the CLI workflow, not slide aesthetics.",
            }
        ],
        "qa": [],
    }


def case_slides(ctx, mode):
    if mode == "adapt":
        shutil.copy2(DEMO_SLIDES / "start.pptx", ctx.input / "start.pptx")
    else:
        shutil.copy2(DEMO_SLIDES / "template.pptx", ctx.input / "template.pptx")
    ctx.initialize(slides=True)
    plan_path = ctx.work / "plan.json"
    write_json(plan_path, slide_plan(mode))
    evidence_path = ctx.output / "evidence_map.json"
    ctx.run(
        "slides:evidence_map",
        "evidence_map.py",
        ["validate", "--plan", plan_path, "--root", ctx.input, "--out", evidence_path],
        slides=True,
    )
    evidence = read_json(evidence_path)
    require(evidence["all_pass"], "synthetic slide evidence map failed")
    deck_path = ctx.output / "deck.pptx"
    if mode == "adapt":
        build_args = ["adapt", "--start", ctx.input / "start.pptx"]
    else:
        build_args = ["build", "--template", ctx.input / "template.pptx"]
    ctx.run(
        "slides:%s" % mode,
        "slidetool.py",
        build_args
        + ["--plan", plan_path, "--out", deck_path, "--root", ctx.input],
        slides=True,
    )
    audit_path = ctx.output / "audit.json"
    ctx.run(
        "slides:audit",
        "slidetool.py",
        [
            "audit",
            "--pptx",
            deck_path,
            "--plan",
            plan_path,
            "--out",
            audit_path,
            "--root",
            ctx.input,
        ],
        slides=True,
    )
    audit = read_json(audit_path)
    require(audit["ok"], "synthetic slide audit failed")
    require(audit["stats"]["visible_slides"] == 1, "synthetic slide count mismatch")
    shutil.copy2(plan_path, ctx.output / "plan.json")
    return ctx.finalize(
        status="partial",
        results={
            "mode": mode,
            "evidence_map": evidence,
            "audit_result": audit,
            "render": {"executed": False, "reason": "intentionally skipped by fast smoke harness"},
        },
        overrides={
            "summary": "Synthetic plan/evidence/%s/audit passed; rendering intentionally not run." % mode,
            "deck": "deck.pptx",
            "evidence_map": "evidence_map.json",
            "audit": audit,
            "render_status": "not_run_intentional",
            "slide_count": audit["stats"]["visible_slides"],
        },
        artifacts=["deck.pptx", "evidence_map.json", "audit.json", "plan.json"],
        uncertainty=[
            "Rendering and visual inspection were intentionally skipped to control runtime; status remains partial."
        ],
        slides=True,
    )


def build_case(package, slides_python, deadline):
    common = (("summary", "string"),)
    if package == "agent-6aefb2fd":
        ctx = SyntheticCase(
            package,
            common
            + (
                ("n_rows", "integer"),
                ("group_tests", "array"),
                ("report", "string"),
                ("analysis_status", "string"),
            ),
            slides_python,
            deadline,
        )
        return ctx, case_agent
    if package == "challenge-a0e888fa":
        ctx = SyntheticCase(
            package,
            common
            + (
                ("cleaned_csv", "string"),
                ("output_rows", "integer"),
                ("imputed_cells", "integer"),
                ("quality_report", "string"),
            ),
            slides_python,
            deadline,
        )
        return ctx, case_clean
    if package == "challenge-c0e1e220":
        ctx = SyntheticCase(
            package,
            common
            + (
                ("p_value", "number"),
                ("effect_size", "number"),
                ("statistics", "string"),
                ("report", "string"),
            ),
            slides_python,
            deadline,
        )
        return ctx, case_stats
    if package == "challenge-9562cc8d":
        ctx = SyntheticCase(
            package,
            common
            + (
                ("figure_svg", "string"),
                ("manifest", "string"),
                ("validation", "object"),
            ),
            slides_python,
            deadline,
        )
        return ctx, case_figure
    if package == "challenge-c6011c12":
        ctx = SyntheticCase(
            package,
            common
            + (
                ("registry", "string"),
                ("validation", "string"),
                ("generated_svg", "string"),
                ("structural_fixture", "boolean"),
            ),
            slides_python,
            deadline,
        )
        return ctx, case_style
    if package == "challenge-f2630d48":
        ctx = SyntheticCase(
            package,
            common
            + (
                ("plan_path", "string"),
                ("audit_path", "string"),
                ("labels_verified", "integer"),
                ("reviewed_output", "string"),
            ),
            slides_python,
            deadline,
            extra_case={
                "target_language": "en",
                "replacements": [
                    {"id": "title", "from": "Control", "to": "Control (n = 3)"},
                    {"id": "axis", "from": "bad", "to": "H₂O at 25 °C"},
                ],
            },
        )
        return ctx, case_labels
    if package == "challenge-aa714625":
        ctx = SyntheticCase(
            package,
            common
            + (
                ("artwork", "string"),
                ("preflight", "string"),
                ("output_format", "string"),
                ("visual_review", "string"),
            ),
            slides_python,
            deadline,
        )
        return ctx, case_export
    if package.startswith("ppt-"):
        ctx = SyntheticCase(
            package,
            common
            + (
                ("deck", "string"),
                ("evidence_map", "string"),
                ("audit", "object"),
                ("render_status", "string"),
                ("slide_count", "integer"),
            ),
            slides_python,
            deadline,
        )
        mode = "adapt" if package == "ppt-6ad93034" else "build"
        return ctx, lambda current, selected=mode: case_slides(current, selected)
    raise SmokeFailure("unregistered package: %s" % package)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--slides-python", default=None, help="Python with python-pptx and Pillow")
    args = parser.parse_args(argv)
    started = time.monotonic()
    deadline = started + 225.0
    results = []
    try:
        slides_python = choose_slides_python(args.slides_python)
    except Exception as exc:
        print(json.dumps({"ok": False, "n_cases": 0, "results": [{"error": str(exc)}]}, ensure_ascii=False))
        return 1

    for package in PACKAGES:
        case_started = time.monotonic()
        ctx = None
        record = {"package": package, "ok": False}
        try:
            ctx, function = build_case(package, slides_python, deadline)
            final = function(ctx)
            record.update(
                {
                    "ok": True,
                    "case_id": ctx.case_id,
                    "status": final["status"],
                    "init": ctx.init_summary,
                    "final": final,
                    "commands": ctx.commands,
                }
            )
            print(
                "PASS %-24s status=%-7s commands=%d %.2fs"
                % (package, final["status"], len(ctx.commands), time.monotonic() - case_started),
                flush=True,
            )
        except Exception as exc:
            record["error"] = str(exc)
            record["traceback"] = traceback.format_exc().splitlines()[-6:]
            if ctx is not None:
                record["case_id"] = ctx.case_id
                record["commands"] = ctx.commands
            print("FAIL %-24s %s" % (package, exc), flush=True)
        finally:
            if ctx is not None:
                ctx.close()
        record["seconds"] = round(time.monotonic() - case_started, 3)
        results.append(record)

    ok = len(results) == len(PACKAGES) and all(item.get("ok") for item in results)
    report = {"ok": ok, "n_cases": len(results), "results": results}
    print(json.dumps(report, ensure_ascii=False, indent=2), flush=True)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
