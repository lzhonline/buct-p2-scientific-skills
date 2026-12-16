#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Focused synthetic regressions for challenge-9562cc8d/scripts/figtool.py.

These are local audit cases only; they are not official competition cases or scores.
"""
from __future__ import annotations

import argparse
import contextlib
import copy
import csv
import io
import json
import os
import sys
import xml.etree.ElementTree as ET

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "submissions", "challenge-9562cc8d", "scripts")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)
import figtool  # noqa: E402


def write_csv(path, header, rows):
    with open(path, "w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(header)
        writer.writerows(rows)


def run_plot(tmp, name, data, spec, formats="svg"):
    spec = dict(spec, name=name, formats=formats)
    spec_path = os.path.join(tmp, name + ".spec.json")
    figtool.vk.write_json(spec_path, spec)
    out = os.path.join(tmp, name + ".out")
    args = argparse.Namespace(data=data, spec=spec_path, out=out, formats=None)
    with contextlib.redirect_stdout(io.StringIO()):
        rc = figtool.cmd_plot(args)
    assert rc == 0, (name, rc)
    manifest_path = os.path.join(out, "figures", name + ".manifest.json")
    return out, figtool.vk.read_json(manifest_path)


def test_aggregation_grouping_and_artifacts(tmp):
    data = os.path.join(tmp, "grouped.csv")
    write_csv(data, ["group", "a", "b"], [
        ["A", 1, 10], ["A", 3, 20], ["A", 100, 30],
        ["B", 2, 40], ["B", 4, 50], ["B", 8, 60],
    ])
    with open(data, "r", encoding="utf-8", newline="") as handle:
        lines = handle.read().splitlines()
    with open(data, "w", encoding="utf-8", newline="") as handle:
        handle.write("\n".join(lines[:4] + [""] + lines[4:]) + "\n")
    out, manifest = run_plot(tmp, "grouped_median", data, {
        "chart": "bar", "title": "Synthetic grouped medians",
        "x": {"column": "group", "label": "Group"},
        "y": [{"column": "a", "label": "Series A", "unit": "u"},
              {"column": "b", "label": "Series B", "unit": "u"}],
        "aggregate": "median", "error": "se", "y_scale": "log",
        "y_label": "Response (u)",
    }, formats="svg,png,pdf")
    assert manifest["validation"]["ok"], manifest["validation"]
    assert manifest["y_scale"] == "log"
    assert len(manifest["elements"]) == 4
    a = [e for e in manifest["elements"] if e["series"] == "Series A"]
    b = [e for e in manifest["elements"] if e["series"] == "Series B"]
    assert [e["value"] for e in a] == [3, 4], a
    assert [e["value"] for e in b] == [20, 50], b
    assert [e["source_rows"] for e in a] == [[2, 3, 4], [6, 7, 8]], a
    assert all(e["source"]["aggregate"] == "median" for e in manifest["elements"])
    assert all(e["error"] > 0 for e in manifest["elements"])
    positions = {(e["series"], e["x"]): e["plot_position"] for e in manifest["elements"]}
    assert positions[("Series A", "A")] != positions[("Series B", "A")]
    assert positions[("Series A", "B")] != positions[("Series B", "B")]

    tampered = copy.deepcopy(manifest)
    tampered["elements"][0]["value"] += 1
    report = figtool.validate_manifest(tampered, data)
    assert not report["ok"] and report["stats"]["mismatches"], report
    dropped = copy.deepcopy(manifest)
    dropped["elements"][0]["source_rows"] = dropped["elements"][0]["source_rows"][:2]
    report = figtool.validate_manifest(dropped, data)
    assert not report["ok"] and any("source group mismatch" in e for e in report["errors"]), report
    missing = copy.deepcopy(manifest)
    missing["formats"]["png"] = "figures/not-created.png"
    report = figtool.validate_manifest(missing, artifact_root=out)
    assert not report["ok"] and any("missing or empty" in e for e in report["errors"]), report

    assert figtool._aggregate_values([1, 2, 9], "sum") == 12
    assert figtool._aggregate_values([1, 2, 9], "min") == 1
    assert figtool._aggregate_values([1, 2, 9], "max") == 9
    assert figtool._aggregate_values([1, 2, 9], "count") == 3
    return {"elements": 4, "aggregate": "median", "grouped_offsets": True, "artifact_guards": True}


def test_multiseries_log_line(tmp):
    data = os.path.join(tmp, "logline.csv")
    write_csv(data, ["x", "a", "b"], [[1, 2, 3], [10, 20, 30], [100, 200, 300]])
    _out, manifest = run_plot(tmp, "log_line", data, {
        "chart": "line", "title": "Synthetic log series", "x": "x",
        "y": [{"column": "a", "label": "A"}, {"column": "b", "label": "B"}],
        "xscale": "log", "yscale": "log", "error": "none",
        "y_label": "Value",
    })
    assert manifest["x_scale"] == manifest["y_scale"] == "log"
    assert len(manifest["elements"]) == 6
    assert manifest["validation"]["ok"], manifest["validation"]
    return {"series": 2, "points_per_series": 3, "x_scale": "log", "y_scale": "log"}


def test_structure_preserving_text_edit(tmp):
    svg = os.path.join(tmp, "structured.svg")
    content = """<svg xmlns="http://www.w3.org/2000/svg" width="300" height="100">
<text id="title" x="10" y="20" style="font-family:DejaVu Sans;fill:#111"><tspan id="left" fill="#f00">Alpha</tspan><tspan id="right" dy="2">Beta</tspan></text>
<text id="xlab">Dose (mg)</text><text id="keep">Keep</text>
</svg>"""
    with open(svg, "w", encoding="utf-8") as handle:
        handle.write(content)
    manifest_path = os.path.join(tmp, "structured.manifest.json")
    figtool.vk.write_json(manifest_path, {
        "chart": "line", "title": "AlphaBeta", "y_label": "AlphaBeta",
        "x": {"label": "Dose", "unit": "mg"},
        "series": [{"name": "AlphaBeta"}, {"name": "Other"}],
        "elements": [], "formats": {},
    })
    # The second series must also be visible for this synthetic validator fixture.
    root = ET.parse(svg).getroot()
    other = ET.SubElement(root, "{%s}text" % figtool.SVG_NS)
    other.text = "Other"
    ET.ElementTree(root).write(svg, encoding="utf-8", xml_declaration=True)
    ops_path = os.path.join(tmp, "structured.ops.json")
    figtool.vk.write_json(ops_path, [
        {"op": "set_text", "match": "AlphaBeta", "replace": "GammaDelta"},
        {"op": "replace_text_all", "from": "Dose", "to": "Concentration"},
    ])
    edited = os.path.join(tmp, "structured.edited.svg")
    args = argparse.Namespace(svg=svg, ops=ops_path, out=edited, preview_dir=None, manifest=manifest_path)
    with contextlib.redirect_stdout(io.StringIO()):
        rc = figtool.cmd_edit_svg(args)
    assert rc == 0
    tree = ET.parse(edited)
    title = figtool._find_by_id(tree.getroot(), "title")
    assert title is not None
    assert title.attrib == {"id": "title", "x": "10", "y": "20", "style": "font-family:DejaVu Sans;fill:#111"}
    tspans = list(title)
    assert len(tspans) == 2
    assert tspans[0].attrib == {"id": "left", "fill": "#f00"}
    assert tspans[1].attrib == {"id": "right", "dy": "2"}
    assert "".join(title.itertext()) == "GammaDelta"
    texts, _ = figtool._svg_texts(edited)
    assert "Keep" in texts and "Concentration (mg)" in texts, texts
    manifest = figtool.vk.read_json(manifest_path)
    assert manifest["title"] == manifest["y_label"] == "GammaDelta"
    assert manifest["series"][0]["name"] == "GammaDelta"
    assert manifest["x"]["label"] == "Concentration (mg)" and manifest["x"]["unit"] == ""
    report = figtool.validate_manifest(manifest, svg_path=edited)
    assert report["ok"], report
    assert manifest["validation"]["stale_after_edit"]
    # Export registration and validation must both target the edited SVG.
    with contextlib.redirect_stdout(io.StringIO()):
        rc = figtool.cmd_export(argparse.Namespace(svg=edited, out=tmp, formats="svg", manifest=manifest_path))
    assert rc == 0
    with contextlib.redirect_stdout(io.StringIO()):
        rc = figtool.cmd_validate(argparse.Namespace(manifest=manifest_path, data=None, svg=edited))
    assert rc == 0
    final_manifest = figtool.vk.read_json(manifest_path)
    assert final_manifest["validation"]["ok"]
    assert final_manifest["validated_svg"] == os.path.abspath(edited)
    assert final_manifest["formats"]["svg"].endswith("structured.edited.svg")
    return {"text_nodes_preserved": True, "tspans_preserved": 2, "attributes_preserved": True,
            "manifest_synced": True, "edited_export_validated": True}


def test_box_and_heatmap_validation(tmp):
    data = os.path.join(tmp, "matrix.csv")
    write_csv(data, ["group", "a", "b"], [
        ["A", 1, 10], ["A", 3, 30], ["B", 2, 20], ["B", 6, 60], ["C", "", ""],
    ])
    _box_out, box = run_plot(tmp, "box_custom_label", data, {
        "chart": "box", "title": "Synthetic box", "x": {"column": "group", "label": "Group"},
        "y": [{"column": "a", "label": "Custom series label"}],
    })
    assert box["validation"]["ok"], box["validation"]
    heat_out, heat = run_plot(tmp, "heatmap", data, {
        "chart": "heatmap", "title": "Synthetic heatmap", "x": {"column": "group", "label": "Group"},
        "y": ["a", "b"],
    })
    assert heat["validation"]["ok"], heat["validation"]
    assert heat["validation"]["stats"]["elements_checked"] == 6
    assert heat["matrix"] == [[2.0, 20.0], [4.0, 40.0], [None, None]], heat["matrix"]
    json.dumps(heat, allow_nan=False)  # missing cells must remain standards-compliant null
    tampered = copy.deepcopy(heat)
    tampered["matrix"][0][0] = 99
    report = figtool.validate_manifest(tampered, data)
    assert not report["ok"] and any("heatmap mismatch" in e for e in report["errors"]), report
    assert os.path.isfile(os.path.join(heat_out, "figures", "heatmap.svg"))
    return {"box_custom_label_ok": True, "heatmap_cells_checked": 6,
            "heatmap_missing_cells_null": True, "heatmap_tamper_detected": True}


def test_single_observation_error_bars_rejected(tmp):
    data = os.path.join(tmp, "single_groups.csv")
    write_csv(data, ["group", "value"], [["A", 10], ["B", 12]])
    spec = {"chart": "bar", "title": "Single observations", "x": "group", "y": ["value"]}
    with contextlib.redirect_stdout(io.StringIO()):
        try:
            run_plot(tmp, "undefined_sd", data, spec)
            raise AssertionError("n=1 sample SD was silently accepted")
        except ValueError as exc:
            assert "undefined for n=1" in str(exc), exc
    _out, manifest = run_plot(tmp, "single_no_error", data, dict(spec, error="none"))
    assert manifest["validation"]["ok"]
    assert all(e["n"] == 1 and e["error_kind"] is None for e in manifest["elements"])
    tampered = copy.deepcopy(manifest)
    tampered["elements"][0].update({"error_kind": "sd", "error": 0.0})
    report = figtool.validate_manifest(tampered, data)
    assert not report["ok"] and any("undefined for n=1" in e for e in report["errors"]), report
    return {"n1_sd_se_rejected": True, "explicit_none_succeeds": True, "validator_rejects_zero_sd": True}


def main():
    tmp = figtool.vk.selftest_dir("audit_figtool_")
    checks = {
        "aggregation_grouping_artifacts": test_aggregation_grouping_and_artifacts(tmp),
        "multiseries_log_line": test_multiseries_log_line(tmp),
        "structure_preserving_text_edit": test_structure_preserving_text_edit(tmp),
        "box_heatmap_validation": test_box_and_heatmap_validation(tmp),
        "single_observation_errors": test_single_observation_error_bars_rejected(tmp),
    }
    print(json.dumps({"ok": True, "synthetic_only": True, "tmp": tmp, "checks": checks},
                     ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
