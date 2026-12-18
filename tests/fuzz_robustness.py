#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Deterministic, offline robustness fuzzing for the real submission entry points.

All inputs are small synthetic fixtures in an external temporary directory.  The
parent runs each family in a short-lived subprocess so a hang or hard crash is a
test failure rather than a stuck test run.  There are deliberately no xfails:
a malformed input that is silently accepted, a non-finite JSON report, or a
success claim on a failed audit is reported as a failure.

Run: python -B tests/fuzz_robustness.py [--full]
Default output is a compact summary plus every failure detail.  --full also
includes all case records.  Output schema: {ok, checks, failures[, cases]}; any
failure exits non-zero.  Every family has a finite subprocess timeout and the
parent has a 900-second global budget; runtime below 90 seconds is not a test.
"""
from __future__ import annotations

import contextlib
import copy
import csv
import importlib.util
import io
import json
import math
import os
from pathlib import Path
import random
import re
import subprocess
import sys
import tempfile
import time
import zipfile
import xml.etree.ElementTree as ET

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
SEED = 20261217
FAMILIES = ("csv", "svg", "pptx", "export", "model")
FAMILY_TIMEOUTS = {"csv": 90, "svg": 90, "pptx": 180, "export": 120, "model": 120}
GLOBAL_TIMEOUT = 900.0
MIN_DISTORTED_CASES = 1000


def load_module(name, relative):
    path = ROOT / relative
    spec = importlib.util.spec_from_file_location(name, str(path))
    if spec is None or spec.loader is None:
        raise RuntimeError("cannot load real module: " + str(path))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def finite_float(text):
    value = float(text)
    if not math.isfinite(value):
        raise ValueError("non-finite JSON float")
    return value


def reject_constant(text):
    raise ValueError("non-finite JSON constant: " + text)


def assert_finite(value, path="report"):
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("non-finite number at " + path)
    if isinstance(value, dict):
        for key, item in value.items():
            assert_finite(item, path + "." + str(key))
    elif isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            assert_finite(item, "%s[%d]" % (path, index))


def strict_json(text):
    value = json.loads(text, parse_float=finite_float, parse_constant=reject_constant)
    assert_finite(value)
    return value


def strict_file(path):
    return strict_json(Path(path).read_text(encoding="utf-8"))


def short(value, limit=360):
    text = str(value)
    return text if len(text) <= limit else text[:limit] + "..."


def record(case_id, family, kind, ok, observed, error=None, distorted=True):
    item = {
        "id": case_id,
        "family": family,
        "kind": kind,
        "ok": bool(ok),
        "distorted": bool(distorted),
        "observed": observed,
    }
    if error:
        item["error"] = short(error, 4000)
    return item


def call_main(module, argv):
    """Call the real CLI main while treating an escaping exception as a bug."""
    stdout, stderr = io.StringIO(), io.StringIO()
    try:
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            rc = module.main([str(value) for value in argv])
        if isinstance(rc, SystemExit):
            rc = rc.code
        return {"rc": rc, "stdout": stdout.getvalue(), "stderr": stderr.getvalue(),
                "exception": None}
    except SystemExit as exc:
        return {"rc": exc.code, "stdout": stdout.getvalue(), "stderr": stderr.getvalue(),
                "exception": None}
    except Exception as exc:  # an exception escaping main is never an expected rejection
        return {"rc": None, "stdout": stdout.getvalue(), "stderr": stderr.getvalue(),
                "exception": "%s: %s" % (type(exc).__name__, short(exc))}


def output_json(call):
    """Return (channel, strict JSON) for exactly one JSON output channel."""
    found = []
    errors = []
    for channel in ("stdout", "stderr"):
        text = call[channel].strip()
        if not text:
            continue
        try:
            found.append((channel, strict_json(text)))
        except Exception as exc:
            errors.append("%s is not finite JSON: %s" % (channel, short(exc)))
    if errors:
        raise ValueError("; ".join(errors))
    if not found:
        raise ValueError("CLI emitted no JSON report")
    return found[-1]


def run_csv(work):
    figtool = load_module("fuzz_figtool_csv", "submissions/challenge-9562cc8d/scripts/figtool.py")
    rng = random.Random(SEED + 1)
    fixtures = []
    empties = [b"", b"\n", b"\r\n\r\n", b"\xef\xbb\xbf"]
    for index, payload in enumerate(empties):
        fixtures.append(("empty-%02d" % index, "empty", payload, "invalid"))

    malformed = [
        'x,y\n"unterminated,1\n',
        'x,y\n"A,1\nB,2\n',
        'x,y\n"A""B,1\n',
        'x,y\n"中文,1\n',
        'x,y\n"A,B",1\n"C,2\n',
        'x,y\n"A\nB,1\n',
        'x,y\n"\\,1\n',
        'x,y\n"emoji 😀,1\n',
    ]
    for index, payload in enumerate(malformed):
        fixtures.append(("truncated-quote-%02d" % index, "truncated_or_unclosed_quote", payload, "invalid"))

    quoted = [
        'x,y\n"A,B",1\n',
        'x,y\n"A""B",2\n',
        'x,y\n" line ",3\n',
        'x;y\n"A;B";4\n',
        'x\ty\n"A\tB"\t5\n',
        'x|y\n"A|B"|6\n',
        'x,y\r\n"中文, 测试",7\r\n',
        'x,y\n"emoji 😀",8\n',
    ]
    for index, payload in enumerate(quoted):
        fixtures.append(("quoted-%02d" % index, "quoted_valid", payload, "valid"))

    unicode_values = ["中文", "😀", "H₂O", "25 °C", "München", "العربية", "e\u0301", "１２３"]
    for index, value in enumerate(unicode_values):
        payload = "group,value,label\n%s,%d,%s\n" % (value, index + 1, value)
        fixtures.append(("unicode-%02d" % index, "unicode", payload, "valid"))

    alphabet = "abcXYZ019中文😀"
    long_values = [
        "x," + "a" * 4096 + "\nA,1\n",
        ",".join("column_" + str(i) for i in range(128)) + "\n" + ",".join(str(i) for i in range(128)) + "\n",
        "x,y\n" + "".join("A,%d\n" % i for i in range(256)),
        "x,y\n" + "".join(rng.choice(alphabet) for _ in range(8192)) + ",1\n",
        "x,y\nA," + "9" * 8192 + "\n",
        "x,y\n" + "中" * 8192 + ",1\n",
        "x,y\nA,1\n" + "B,2\n" * 4096,
        "x,y\nA," + "z" * 140000 + "\n",
    ]
    for index, payload in enumerate(long_values):
        # csv's bounded field-size limit may honestly reject the final oversized field.
        expectation = "bounded" if index == len(long_values) - 1 else "valid"
        fixtures.append(("long-%02d" % index, "long_input", payload, expectation))

    extremes = ["1e309", "-1e309", "NaN", "Infinity", "-Infinity", "1e-324",
                "1.7976931348623157e308", "-1.7976931348623157e308"]
    for index, value in enumerate(extremes):
        fixtures.append(("extreme-%02d" % index, "extreme_number", "x,y\nA,%s\n" % value, "valid"))

    # Fixed-seed randomized malformed and *valid* CSV.  Valid controls are not
    # required to fail: delimiter/quote/BOM/blank-line/multiline combinations
    # are ordinary CSV and a rejection is a robustness failure.
    for index in range(160):
        delimiter = rng.choice([",", ";", "\t", "|"])
        newline = rng.choice(["\n", "\r\n", "\r"])
        content_alphabet = "abcXYZ019 中文😀;,\t|\\\n\r"
        content = "".join(rng.choice(content_alphabet) for _ in range(rng.randrange(0, 80)))
        content = content.replace('"', "")  # the opening quote below is genuinely unclosed
        payload = ("x" + delimiter + "y" + newline + '"unclosed-' + str(index)
                   + delimiter + content)
        if rng.random() < 0.35:
            payload = "\ufeff" + payload
        fixtures.append(("random-malformed-%03d" % index, "random_unclosed_quote",
                         payload, "invalid"))

    valid_atoms = ["", "plain", "a,b", "a;b", "a|b", "a\tb", 'a"b', "中文",
                   "😀", "line1\nline2", "NaN", "Infinity", "-Infinity",
                   "1e309", "-1e309", "1e-324", "9" * 300, "x" * 2048]
    for index in range(160):
        delimiter = rng.choice([",", ";", "\t", "|"])
        quotechar = rng.choice(['"', "'"])
        lineterminator = rng.choice(["\n", "\r\n"])
        stream = io.StringIO(newline="")
        writer = csv.writer(stream, delimiter=delimiter, quotechar=quotechar,
                            quoting=rng.choice([csv.QUOTE_MINIMAL, csv.QUOTE_ALL]),
                            lineterminator=lineterminator)
        columns = rng.randrange(2, 9)
        writer.writerow(["column_%d" % col for col in range(columns)])
        for row in range(rng.randrange(1, 13)):
            if row and rng.random() < 0.25:
                writer.writerow([])  # legal blank record, ignored by the inspector
            writer.writerow([rng.choice(valid_atoms) for _ in range(columns)])
        payload = stream.getvalue()
        if rng.random() < 0.4:
            payload = "\ufeff" + payload
        fixtures.append(("random-valid-%03d" % index, "random_valid", payload, "valid"))

    invalid_byte_sequences = [b"\x80", b"\xff", b"\xfe", b"\xc0\xaf", b"\xe0\x80\xaf",
                              b"\xf0\x80\x80\xaf", b"\xed\xa0\x80", b"\xf4\x90\x80\x80",
                              b"\xc2", b"\xe2\x82", b"\xf0\x9f\x98"]
    for index in range(40):
        # These are malformed UTF-8, but the real CLI explicitly supports legacy
        # encodings.  Therefore either an honest table or an inspection error is
        # acceptable; a crash/non-JSON report is not.
        raw = b"group,value\nA,1\nB," + rng.choice(invalid_byte_sequences) + b"tail\n"
        fixtures.append(("invalid-utf8-%03d" % index, "encoding_fallback", raw, "bounded"))

    results = []
    for index, (name, kind, payload, expectation) in enumerate(fixtures):
        case_id = "csv-%03d-%s" % (index, name)
        case_dir = work / ("case-%03d" % index)
        case_dir.mkdir()
        path = case_dir / "synthetic.csv"
        path.write_bytes(payload if isinstance(payload, bytes) else payload.encode("utf-8"))
        call = call_main(figtool, ["inspect", "--input", str(case_dir)])
        try:
            if call["exception"]:
                raise ValueError("uncaught CLI exception: " + call["exception"])
            _channel, report = output_json(call)
            errors = report.get("errors") or []
            tables = report.get("tables") or []
            structurally_honest = isinstance(report, dict) and call["rc"] == 0
            if expectation == "invalid":
                ok = structurally_honest and bool(errors)
                error = None if ok else "malformed CSV was accepted without an inspection error"
            elif expectation == "valid":
                ok = structurally_honest and not errors and len(tables) == 1
                error = None if ok else "valid synthetic CSV failed inspection"
            else:
                ok = structurally_honest and (bool(errors) or len(tables) == 1)
                error = None if ok else "oversized CSV caused an invalid/empty inspection report"
            observed = {"rc": call["rc"], "inspection_errors": len(errors),
                        "tables": len(tables), "first_error": short(errors[0]) if errors else None}
        except Exception as exc:
            ok, error = False, short(exc)
            observed = {"rc": call["rc"], "stdout": short(call["stdout"]),
                        "stderr": short(call["stderr"])}
        distorted = (expectation != "valid" or kind in
                     ("long_input", "extreme_number", "random_valid", "encoding_fallback"))
        results.append(record(case_id, "csv", kind, ok, observed, error, distorted=distorted))
    for index, argv in enumerate(([], ["inspect", "--input"], ["plot"], ["edit-svg"],
                                  ["export"], ["validate"], ["not-a-command"])):
        call = call_main(figtool, argv)
        ok = (not call["exception"] and call["rc"] not in (0, None)
              and "usage" in (call["stderr"] + call["stdout"]).lower())
        results.append(record("csv-cli-%02d" % index, "csv", "argparse_boundary", ok,
                              {"rc": call["rc"], "stderr": short(call["stderr"], 160)},
                              None if ok else "malformed CLI argv was not rejected by argparse"))
    return results


def label_fixture(label, case_dir, two=False):
    case_dir.mkdir(parents=True, exist_ok=True)
    replacements = [{"id": "title-plan", "from": "old title", "to": "New title"}]
    if two:
        replacements.append({"id": "axis-plan", "from": "old axis", "to": "Axis label"})
    case_path = case_dir / "case.json"
    case_path.write_text(json.dumps({"case_id": "synthetic-fuzz", "target_language": "en",
                                    "replacements": replacements}), encoding="utf-8")
    plan = label.build_plan(str(case_path))
    source = case_dir / "source.svg"
    edited = case_dir / "edited.svg"
    source_text = ("<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 200 100'>"
                   "<path id='curve' d='M0 0L10 10'/><text id='title-node'>old title</text>"
                   + ("<text id='axis-node'>old axis</text>" if two else "") + "</svg>")
    source.write_text(source_text, encoding="utf-8")
    target_map = {"title-plan": "title-node"}
    if two:
        target_map["axis-plan"] = "axis-node"
    observed = {
        "reviewed_output": str(edited), "observation_method": "agent_visual_review",
        "source_svg": str(source), "edited_svg": str(edited),
        "target_element_map": target_map, "target_element_ids": list(target_map.values()),
        "labels": [{"id": row["id"], "text": row["expected"], "language": "en"}
                   for row in plan["labels"]],
        "extra_labels": [], "unrequested_languages": [],
        "layout": {key: {"checked": True, "issues": []} for key in
                   ("line_breaks", "overlap", "occlusion", "non_target_changes")},
    }
    return plan, observed, edited


def run_svg(work):
    figtool = load_module("fuzz_figtool_svg", "submissions/challenge-9562cc8d/scripts/figtool.py")
    label = load_module("fuzz_labelcheck", "submissions/challenge-f2630d48/scripts/labelcheck.py")

    def mock_renderer(svg_path, plan_path=None, map_path=None, browser=None):
        """Platform-neutral fresh-executor fixture; real Edge is audited elsewhere."""
        mapping = label.read_json(map_path or plan_path)
        mapping = mapping.get("target_element_map", mapping)
        root = ET.parse(svg_path).getroot()
        viewbox = [float(value) for value in (root.get("viewBox") or "0 0 200 100").split()]
        canvas = dict(zip(("x", "y", "width", "height"), viewbox))
        labels = []
        for plan_id, element_id in mapping.items():
            nodes = root.findall(".//*[@id='%s']" % element_id)
            node = nodes[0]
            x = float(node.get("x", "0").split()[0]) if node.get("x", "0").split()[0] != "bad" else 0.0
            y = float(node.get("y", "0").split()[0]) if node.get("y", "0").split()[0] != "bad" else 0.0
            labels.append({"plan_id": plan_id, "id": element_id, "element_id": element_id,
                           "x": x, "y": y - 12.0, "width": 50.0, "height": 15.0, "font_size": 10.0})
        return {"status": "success", "executed": True, "renderer_computed": True,
                "browser_path": "mock-fuzz-browser", "user_agent": "mock fresh fuzz executor",
                "coordinate_space": "svg_user_units", "source_sha256": label.sha256_file(svg_path),
                "target_element_map": mapping, "canvas": canvas, "labels": labels}
    label.measure_svg_text = mock_renderer
    invalid = [
        "", "<svg>", "<svg><g></svg>", "<svg><text a='1' a='2'/></svg>",
        "<svg>&undefined;</svg>", "<svg/><svg/>", "not xml at all",
        "<svg><x:use/></svg>", "<svg>\x01</svg>", "<svg><!-- broken</svg>",
        "<svg><![CDATA[broken</svg>", "<svg xmlns='bad'><</svg>",
    ]
    deep = []
    for depth in (64, 128, 256, 512, 768, 1024):
        deep.append("<svg xmlns='http://www.w3.org/2000/svg'>" + "<g>" * depth
                    + "<text>deep</text>" + "</g>" * depth + "</svg>")
    cycles = [
        "<svg xmlns='http://www.w3.org/2000/svg'><g id='a'><use href='#a'/></g></svg>",
        "<svg xmlns='http://www.w3.org/2000/svg' xmlns:xlink='http://www.w3.org/1999/xlink'><g id='a'><use xlink:href='#a'/></g></svg>",
        "<svg xmlns='http://www.w3.org/2000/svg'><g id='a'><use href='#b'/></g><g id='b'><use href='#a'/></g></svg>",
        "<svg xmlns='http://www.w3.org/2000/svg'><g id='a'><use href='#b'/></g><g id='b'><use href='#c'/></g><g id='c'><use href='#a'/></g></svg>",
        "<svg xmlns='http://www.w3.org/2000/svg'><defs><g id='a'><use href='#a'/></g></defs><use href='#a'/></svg>",
        "<svg xmlns='http://www.w3.org/2000/svg'><g id='a'><g><use href='#a'/></g></g></svg>",
    ]
    fixtures = ([("invalid-%02d" % i, "invalid_xml", text, "invalid") for i, text in enumerate(invalid)]
                + [("deep-%02d" % i, "deep_nesting", text, "valid") for i, text in enumerate(deep)]
                + [("cycle-%02d" % i, "cyclic_use", text, "valid") for i, text in enumerate(cycles)])
    malformed_templates = [
        "<svg", "<svg><g>", "<svg></g></svg>", "<svg a='1' a='2'/>",
        "<svg>&undefined;</svg>", "<svg>\x01</svg>", "<svg/><g/>",
        "<svg><x:g/></svg>", "<svg><!-- broken</svg>",
        "<svg><![CDATA[broken</svg>", "<svg><g id='x'></svg>",
        "<svg><text>&quot;</text>",
    ]
    for index in range(120):
        template = malformed_templates[index % len(malformed_templates)]
        # Random but XML-safe padding changes locations without changing the
        # guaranteed malformed construct.
        fixtures.append(("random-invalid-%03d" % index, "random_invalid_xml",
                         template + ("" if index % 2 else " "), "invalid"))

    huge_values = ["1e9999", "-1e9999", "999999999999999999999999999999",
                   "3.402823e38", "1.7976931348623157e308"]
    external_targets = ["https://example.invalid/a.svg#x", "file:///definitely/missing.svg",
                        "//example.invalid/image.png", "../outside.svg#node"]
    for index in range(120):
        local_rng = random.Random(SEED + 2000 + index)
        children = []
        node_count = local_rng.randrange(4, 34)
        duplicate_id = "duplicate" if index % 3 == 0 else "node-%d" % index
        for node in range(node_count):
            node_id = duplicate_id if node % 5 == 0 else "n-%d-%d" % (index, node)
            number = local_rng.choice(huge_values) if node % 7 == 0 else str(local_rng.randrange(-10000, 10001))
            transform = local_rng.choice([
                "", " transform='matrix(1 0 0 1 10 20)'",
                " transform='scale(0)'", " transform='rotate(1e9999)'",
                " transform='translate(%s %s)'" % (number, number),
            ])
            hidden = local_rng.choice(["", " visibility='hidden'", " display='none'",
                                       " style='display:none;opacity:0'"])
            tag = local_rng.choice(["g", "rect", "text", "path"])
            if tag == "g":
                children.append("<g id='%s'%s%s><text>node %d</text></g>" %
                                (node_id, transform, hidden, node))
            elif tag == "rect":
                children.append("<rect id='%s' x='%s' y='0' width='10' height='20'%s%s/>" %
                                (node_id, number, transform, hidden))
            elif tag == "path":
                children.append("<path id='%s' d='M0 0L%s 20'%s%s/>" %
                                (node_id, number, transform, hidden))
            else:
                children.append("<text id='%s' x='%s'%s%s>node %d 中文</text>" %
                                (node_id, number, transform, hidden, node))
        if index % 2 == 0:
            children.append("<g id='cycle-a'><use href='#cycle-b'/></g>"
                            "<g id='cycle-b'><use href='#cycle-a'/></g>")
        if index % 4 == 0:
            target = local_rng.choice(external_targets)
            children.append("<image id='external' href='%s' width='1' height='1'/>" % target)
            children.append("<use id='external-use' href='%s'/>" % target)
        text = ("<svg xmlns='http://www.w3.org/2000/svg' "
                "xmlns:xlink='http://www.w3.org/1999/xlink' viewBox='0 0 200 100'>"
                + "".join(children) + "</svg>")
        # Duplicate IDs, cycles, hidden nodes, huge coordinates and external
        # references are all well-formed XML; inspect must not label them bad XML.
        fixtures.append(("random-valid-%03d" % index, "random_valid_svg", text, "valid"))

    results = []
    for index, (name, kind, text, expectation) in enumerate(fixtures):
        case_dir = work / ("xml-%02d" % index)
        case_dir.mkdir()
        (case_dir / "synthetic.svg").write_text(text, encoding="utf-8")
        call = call_main(figtool, ["inspect", "--input", str(case_dir)])
        try:
            if call["exception"]:
                raise ValueError("uncaught CLI exception: " + call["exception"])
            _channel, report = output_json(call)
            errors = report.get("errors") or []
            svgs = report.get("svgs") or []
            if expectation == "invalid":
                ok = call["rc"] == 0 and bool(errors)
                error = None if ok else "invalid XML was accepted without an inspection error"
            else:
                ok = call["rc"] == 0 and not errors and len(svgs) == 1
                error = None if ok else "bounded deep/cyclic XML inspection failed"
            observed = {"rc": call["rc"], "inspection_errors": len(errors), "svgs": len(svgs),
                        "first_error": short(errors[0]) if errors else None}
        except Exception as exc:
            ok, error = False, short(exc)
            observed = {"rc": call["rc"], "stdout": short(call["stdout"]),
                        "stderr": short(call["stderr"])}
        results.append(record("svg-%03d-%s" % (index, name), "svg", kind, ok, observed, error))

    one_template = ("<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 200 100'>"
                    "<path id='curve' d='M0 0L10 10'/><text id='title-node' xml:lang='en' %s "
                    "font-size='10' data-bbox=\"%s\">%s</text></svg>")
    one_variants = [
        ("clean-control", "x='15' y='20'", "10,10,50,20", "New title", True),
        ("anchor-outside", "x='90' y='20'", "10,10,50,20", "New title", True),
        ("anchor-missing", "", "10,10,50,20", "New title", False),
        ("anchor-malformed", "x='bad' y='20'", "10,10,50,20", "New title", True),
        ("bbox-nan", "x='15' y='20'", "NaN,10,50,20", "New title", True),
        ("bbox-infinity", "x='15' y='20'", "10,10,Infinity,20", "New title", True),
        ("bbox-negative", "x='15' y='20'", "10,10,-50,20", "New title", True),
        ("bbox-overflow", "x='15' y='20'", "10,10,1e9999,20", "New title", True),
        ("forged-text", "x='15' y='20'", "10,10,50,20", "WRONG ACTUAL TEXT", False),
    ]
    for index, (name, anchor, bbox, actual, expected_pass) in enumerate(one_variants):
        case_dir = work / ("bbox-one-%02d" % index)
        _plan, observed, edited = label_fixture(label, case_dir)
        edited.write_text(one_template % (anchor, bbox, actual), encoding="utf-8")
        try:
            report = label.verify_plan(_plan, observed)
            json.dumps(report, allow_nan=False)
            assert_finite(report)
            ok = report.get("pass") is expected_pass
            error = None if ok else "data-bbox audit returned an incorrect pass/fail state"
            observed_out = {"pass": report.get("pass"), "errors": len(report.get("errors") or []),
                            "label_text_source": report.get("label_text_source")}
        except Exception as exc:
            ok, error = False, "uncaught label audit exception: " + short(exc)
            observed_out = {"exception": short(exc)}
        results.append(record("svg-bbox-%02d-%s" % (index, name), "svg", "forged_data_bbox",
                              ok, observed_out, error, distorted=(name != "clean-control")))

    two_variants = [
        ("overlap", "x='15' y='15' data-bbox='10,10,50,20'",
         "x='45' y='20' data-bbox='40,15,50,20'", False),
        ("coincident-anchors", "x='20' y='20' data-bbox='0,0,20,20'",
         "x='20' y='20' data-bbox='20,20,40,20'", False),
        ("duplicate-target", "x='15' y='15' data-bbox='10,10,50,20'",
         "x='105' y='65' data-bbox='100,60,50,20'", False),
    ]
    for index, (name, title_attrs, axis_attrs, expected_pass) in enumerate(two_variants):
        case_dir = work / ("bbox-two-%02d" % index)
        plan, observed, edited = label_fixture(label, case_dir, two=True)
        text = ("<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 200 100'>"
                "<path id='curve' d='M0 0L10 10'/><text id='title-node' xml:lang='en' font-size='10' "
                + title_attrs + ">New title</text><text id='axis-node' xml:lang='en' font-size='10' "
                + axis_attrs + ">Axis label</text>"
                + ("<text id='title-node' xml:lang='en'>New title</text>" if name == "duplicate-target" else "")
                + "</svg>")
        edited.write_text(text, encoding="utf-8")
        try:
            report = label.verify_plan(plan, observed)
            json.dumps(report, allow_nan=False)
            assert_finite(report)
            ok = report.get("pass") is expected_pass
            error = None if ok else "forged/overlapping data-bbox was not rejected honestly"
            observed_out = {"pass": report.get("pass"), "errors": len(report.get("errors") or [])}
        except Exception as exc:
            ok, error = False, "uncaught two-label audit exception: " + short(exc)
            observed_out = {"exception": short(exc)}
        results.append(record("svg-bbox-two-%02d-%s" % (index, name), "svg", "forged_data_bbox",
                              ok, observed_out, error, distorted=not expected_pass))
    return results


def rewrite_zip(source, destination, replacements=None, drop=()):
    replacements = replacements or {}
    dropped = set(drop)
    with zipfile.ZipFile(source, "r") as original, zipfile.ZipFile(destination, "w") as changed:
        for item in original.infolist():
            if item.filename not in dropped:
                changed.writestr(item, replacements.get(item.filename, original.read(item.filename)))


def run_pptx(work):
    from pptx import Presentation
    from pptx.chart.data import ChartData
    from pptx.enum.chart import XL_CHART_TYPE
    from pptx.util import Inches

    slidetool = load_module("fuzz_slidetool", "submissions/ppt-6ad93034/scripts/slidetool.py")
    base = work / "base.pptx"
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[1])
    slide.shapes.title.text = "Synthetic native chart"
    chart_data = ChartData()
    chart_data.categories = ["A", "B"]
    chart_data.add_series("Series 1", (1.5, 2.5))
    slide.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(1), Inches(1.8),
                           Inches(9), Inches(4.5), chart_data)
    notes = "Explain the synthetic chart and its two values without reading the title."
    slide.notes_slide.notes_text_frame.text = notes
    prs.save(base)
    plan = {"meta": {"title": "Native chart audit", "audience": "test", "duration_min": 2,
                     "slide_count": 1},
            "slides": [{"type": "content", "layout": "Title and Content",
                        "title": "Synthetic native chart", "bullets": [],
                        "claim": "Synthetic chart values", "evidence": [], "notes": notes}],
            "qa": []}
    plan_path = work / "plan.json"
    plan_path.write_text(json.dumps(plan), encoding="utf-8")
    with zipfile.ZipFile(base) as package:
        chart_xml = package.read("ppt/charts/chart1.xml")
        names = set(package.namelist())
    workbook_name = next(name for name in names if name.startswith("ppt/embeddings/") and name.endswith(".xlsx"))

    variants = [("valid-control", "valid_control", base, False)]
    raw = base.read_bytes()
    for index, size in enumerate((1, 10, 50, len(raw) // 4, len(raw) // 2, len(raw) * 9 // 10)):
        path = work / ("truncated-%02d.pptx" % index)
        path.write_bytes(raw[:size])
        variants.append(("truncated-%02d" % index, "truncated", path, True))
    missing = ["[Content_Types].xml", "_rels/.rels", "ppt/presentation.xml",
               "ppt/slides/slide1.xml", "ppt/charts/chart1.xml", workbook_name,
               "ppt/charts/_rels/chart1.xml.rels"]
    for index, part in enumerate(missing):
        path = work / ("missing-%02d.pptx" % index)
        rewrite_zip(base, path, drop=(part,))
        variants.append(("missing-%02d" % index, "missing_part:" + part, path, True))

    no_series = re.sub(br"<c:ser>.*?</c:ser>", b"", chart_xml, flags=re.S)
    external_pattern = br"<c:externalData\b[^>]*>.*?</c:externalData>"
    no_external = re.sub(external_pattern, b"", chart_xml, flags=re.S)
    duplicate_external = re.sub(br"(" + external_pattern + br")", br"\1\1", chart_xml,
                                count=1, flags=re.S)
    bad_charts = [
        b"", b"<c:chartSpace", chart_xml[:-25], b"not chart xml",
        no_series, no_external, duplicate_external,
        chart_xml.replace(b"<c:ptCount val=\"2\"/>", b"<c:ptCount val=\"3\"/>"),
        chart_xml.replace(b"<c:v>1.5</c:v>", b"<c:v>NaN</c:v>"),
    ]
    for index, xml in enumerate(bad_charts):
        if xml == chart_xml:
            raise AssertionError("synthetic chart mutation %d was a no-op" % index)
        path = work / ("bad-chart-%02d.pptx" % index)
        rewrite_zip(base, path, replacements={"ppt/charts/chart1.xml": xml})
        variants.append(("bad-chart-%02d" % index, "bad_chart_xml", path, True))

    with zipfile.ZipFile(base) as package:
        chart_rels_xml = package.read("ppt/charts/_rels/chart1.xml.rels")
        slide_rels_xml = package.read("ppt/slides/_rels/slide1.xml.rels")
        workbook_bytes = package.read(workbook_name)

    # Formula cells without data_only cached values must not be treated as a
    # verified match against the chart cache.
    from openpyxl import load_workbook
    formula_book = load_workbook(io.BytesIO(workbook_bytes))
    formula_sheet = formula_book.active
    formula_sheet["B2"] = "=1+0.5"
    formula_sheet["B3"] = "=2+0.5"
    formula_stream = io.BytesIO()
    formula_book.save(formula_stream)
    formula_book.close()
    formula_workbook_bytes = formula_stream.getvalue()

    chart_part = "ppt/charts/chart1.xml"
    chart_rels_part = "ppt/charts/_rels/chart1.xml.rels"
    slide_rels_part = "ppt/slides/_rels/slide1.xml.rels"

    def changed(data, new_data, label):
        if new_data == data:
            raise AssertionError("synthetic PPTX mutation was a no-op: " + label)
        return new_data

    def mutate_package(kinds, case_index):
        replacements = {}
        drop = []
        for kind in kinds:
            chart = replacements.get(chart_part, chart_xml)
            chart_rels = replacements.get(chart_rels_part, chart_rels_xml)
            slide_rels = replacements.get(slide_rels_part, slide_rels_xml)
            if kind == "ptCount":
                value = case_index % 8
                token = [b"-1", b"0", b"1", b"3", b"999999", b"abc", b"1.5", b""][value]
                chart = changed(chart, re.sub(br'<c:ptCount\b[^>]*\bval="[^"]*"\s*/>',
                                             b'<c:ptCount val="' + token + b'"/>', chart), kind)
                replacements[chart_part] = chart
            elif kind == "cache-index":
                token = [b"0", b"-1", b"abc", b"2", b"999999"][case_index % 5]
                chart = changed(chart, chart.replace(b'<c:pt idx="1">',
                                                    b'<c:pt idx="' + token + b'">', 1), kind)
                replacements[chart_part] = chart
            elif kind == "missing-numCache":
                chart = changed(chart, re.sub(br"<c:numCache>.*?</c:numCache>", b"", chart,
                                             count=1, flags=re.S), kind)
                replacements[chart_part] = chart
            elif kind == "missing-formula":
                chart = changed(chart, re.sub(br"<c:f>.*?</c:f>", b"", chart, flags=re.S), kind)
                replacements[chart_part] = chart
            elif kind == "external-formula":
                chart = changed(chart, chart.replace(b"Sheet1!", b"[external.xlsx]Sheet1!"), kind)
                replacements[chart_part] = chart
            elif kind == "reversed-formula":
                chart = changed(chart, chart.replace(b"$A$2:$A$3", b"$A$3:$A$2"), kind)
                replacements[chart_part] = chart
            elif kind == "range-count-mismatch":
                chart = changed(chart, chart.replace(b"$B$2:$B$3", b"$B$2:$B$4"), kind)
                replacements[chart_part] = chart
            elif kind == "nonfinite-cache":
                token = [b"NaN", b"Infinity", b"-Infinity", b"1e9999", b"not-a-number"][case_index % 5]
                chart = changed(chart, chart.replace(b"<c:v>1.5</c:v>",
                                                    b"<c:v>" + token + b"</c:v>", 1), kind)
                replacements[chart_part] = chart
            elif kind in ("externalData-rid-missing", "externalData-rid-unknown"):
                match = re.search(br"<c:externalData\b[^>]*>", chart)
                if not match or b"r:id=" not in match.group(0):
                    raise AssertionError("synthetic chart lacks externalData r:id")
                element = match.group(0)
                if kind.endswith("missing"):
                    replacement = re.sub(br'\s+r:id="[^"]*"', b"", element)
                else:
                    replacement = re.sub(br'r:id="[^"]*"', b'r:id="rIdDoesNotExist"', element)
                chart = changed(chart, chart.replace(element, replacement, 1), kind)
                replacements[chart_part] = chart
            elif kind in ("duplicate-externalData", "missing-externalData"):
                if kind.startswith("duplicate"):
                    chart = changed(chart, re.sub(br"(" + external_pattern + br")", br"\1\1",
                                                 chart, count=1, flags=re.S), kind)
                else:
                    chart = changed(chart, re.sub(external_pattern, b"", chart,
                                                 count=1, flags=re.S), kind)
                replacements[chart_part] = chart
            elif kind in ("workbook-target-missing", "workbook-target-external"):
                match = re.search(br'<Relationship\b[^>]*\.xlsx[^>]*/>', chart_rels)
                if not match:
                    raise AssertionError("synthetic workbook relationship not found")
                element = match.group(0)
                if kind.endswith("missing"):
                    replacement = re.sub(br'Target="[^"]*"', b'Target="../embeddings/missing.xlsx"', element)
                else:
                    replacement = re.sub(br'Target="[^"]*"',
                                         b'Target="https://example.invalid/workbook.xlsx" TargetMode="External"', element)
                chart_rels = changed(chart_rels, chart_rels.replace(element, replacement, 1), kind)
                replacements[chart_rels_part] = chart_rels
            elif kind == "duplicate-relationship-id":
                match = re.search(br'<Relationship\b[^>]*\.xlsx[^>]*/>', chart_rels)
                if not match:
                    raise AssertionError("synthetic workbook relationship not found")
                chart_rels = changed(chart_rels, chart_rels.replace(match.group(0),
                                                                   match.group(0) * 2, 1), kind)
                replacements[chart_rels_part] = chart_rels
            elif kind == "corrupt-workbook":
                replacements[workbook_name] = b"not an OOXML workbook\x00\xff"
            elif kind == "formula-without-cached-workbook-value":
                replacements[workbook_name] = formula_workbook_bytes
            elif kind in ("slide-chart-missing", "slide-chart-external"):
                relationships = re.findall(br"<Relationship\b[^>]*/>", slide_rels)
                element = next((item for item in relationships if b'/chart"' in item), None)
                if element is None:
                    raise AssertionError("synthetic slide chart relationship not found")
                target = (b'Target="../charts/missing-chart.xml"' if kind.endswith("missing") else
                          b'Target="https://example.invalid/chart.xml" TargetMode="External"')
                replacement = re.sub(br'Target="[^"]*"', target, element)
                slide_rels = changed(slide_rels, slide_rels.replace(element, replacement, 1), kind)
                replacements[slide_rels_part] = slide_rels
            elif kind == "chart-xml-truncated":
                replacements[chart_part] = chart[:max(1, len(chart) * (case_index % 8 + 1) // 10)]
            elif kind == "chart-duplicate-attribute":
                replacements[chart_part] = changed(
                    chart, chart.replace(b"<c:chartSpace", b"<c:chartSpace fuzz='1' fuzz='2'", 1), kind)
            elif kind == "malformed-chart-relationships":
                replacements[chart_rels_part] = chart_rels[:max(1, len(chart_rels) // 2)]
            elif kind == "drop-workbook":
                drop.append(workbook_name)
            elif kind == "drop-chart-relationships":
                drop.append(chart_rels_part)
            else:
                raise AssertionError("unknown synthetic PPTX mutation: " + kind)
        if not replacements and not drop:
            raise AssertionError("empty PPTX mutation")
        return replacements, drop

    mutation_kinds = [
        "ptCount", "cache-index", "missing-numCache", "missing-formula",
        "external-formula", "reversed-formula", "range-count-mismatch",
        "nonfinite-cache", "externalData-rid-missing", "externalData-rid-unknown",
        "duplicate-externalData", "missing-externalData", "workbook-target-missing",
        "workbook-target-external", "duplicate-relationship-id", "corrupt-workbook",
        "formula-without-cached-workbook-value", "slide-chart-missing",
        "slide-chart-external", "chart-xml-truncated", "chart-duplicate-attribute",
        "malformed-chart-relationships", "drop-workbook", "drop-chart-relationships",
    ]
    combinations = [
        ("ptCount", "cache-index"),
        ("external-formula", "workbook-target-missing"),
        ("externalData-rid-unknown", "duplicate-relationship-id"),
        ("slide-chart-external", "nonfinite-cache"),
        ("reversed-formula", "missing-numCache"),
    ]
    for fuzz_index in range(180):
        kinds = (combinations[fuzz_index % len(combinations)] if fuzz_index % 5 == 4
                 else (mutation_kinds[fuzz_index % len(mutation_kinds)],))
        replacements, drop = mutate_package(kinds, fuzz_index)
        path = work / ("random-%03d.pptx" % fuzz_index)
        rewrite_zip(base, path, replacements=replacements, drop=drop)
        variants.append(("random-%03d" % fuzz_index, "random_combo:" + "+".join(kinds), path, True))

    results = []
    for index, (name, kind, path, distorted) in enumerate(variants):
        audit_path = work / ("audit-%03d.json" % index)
        call = call_main(slidetool, ["audit", "--pptx", str(path), "--plan", str(plan_path),
                                     "--out", str(audit_path)])
        try:
            if call["exception"]:
                raise ValueError("uncaught CLI exception: " + call["exception"])
            channel, output = output_json(call)
            audit = strict_file(audit_path) if audit_path.exists() else None
            if not distorted:
                ok = call["rc"] == 0 and channel == "stdout" and output.get("ok") is True
                ok = ok and audit is not None and audit.get("ok") is True
                error = None if ok else "valid native-chart control did not pass"
            else:
                rejected = call["rc"] not in (0, None)
                output_failure = ((channel == "stdout" and output.get("ok") is False)
                                  or (channel == "stderr" and bool(output.get("error"))))
                audit_failure = audit is None or audit.get("ok") is False
                visual_honest = audit is None or audit.get("visual_review_passed") is False
                ok = rejected and output_failure and audit_failure and visual_honest
                error = None if ok else "corrupt PPTX did not produce a non-zero, honest audit failure"
            observed = {"rc": call["rc"], "json_channel": channel,
                        "audit_written": audit is not None,
                        "audit_ok": audit.get("ok") if audit is not None else None,
                        "output_ok": output.get("ok"), "error": short(output.get("error")) if output.get("error") else None}
        except Exception as exc:
            ok, error = False, short(exc)
            observed = {"rc": call["rc"], "stdout": short(call["stdout"]),
                        "stderr": short(call["stderr"]), "audit_written": audit_path.exists()}
        results.append(record("pptx-%03d-%s" % (index, name), "pptx", kind, ok, observed,
                              error, distorted=distorted))
    return results


def run_export(work):
    export = load_module("fuzz_export_artwork", "submissions/challenge-aa714625/scripts/export_artwork.py")
    script = work / "figure.py"
    script.write_text("import matplotlib.pyplot as plt\n"
                      "def make_figure():\n"
                      "    fig, ax = plt.subplots(figsize=(1, 1))\n"
                      "    ax.plot([0, 1], [0, 1])\n"
                      "    return fig\n", encoding="utf-8")
    base = {"file_name": "figure.tiff", "format": "tiff", "figsize": [1.0, 1.0], "dpi": 30}
    variants = []
    bad_sizes = [[0, 1], [-1, 1], [1, 0], [None, 1], [True, 1], ["1", 1],
                 [float("nan"), 1], [float("inf"), 1], [1], "not-a-size"]
    for index, value in enumerate(bad_sizes):
        variants.append(("size-%02d" % index, "invalid_size", {"figsize": value}))
    bad_dpis = [0, -1, float("nan"), float("inf"), "300", True, {}, [300]]
    for index, value in enumerate(bad_dpis):
        variants.append(("dpi-%02d" % index, "invalid_dpi", {"dpi": value}))
    bad_names = ["../escape.tiff", "..\\escape.tiff", str((work / "absolute.tiff").resolve()),
                 "dir/figure.tiff", "dir\\figure.tiff", ".", "figure.pdf", "bad:name.tiff",
                 "bad\x00name.tiff", "", None, "x" * 600 + ".tiff"]
    for index, value in enumerate(bad_names):
        variants.append(("path-%02d" % index, "invalid_path", {"file_name": value}))

    export_rng = random.Random(SEED + 4)
    bad_config_pool = [
        {"figsize": [0, 1]}, {"figsize": [-1, 1]}, {"figsize": [1]},
        {"figsize": [True, 1]}, {"figsize": [float("nan"), 1]},
        {"dpi": 0}, {"dpi": -300}, {"dpi": float("inf")}, {"dpi": True},
        {"file_name": "../escape.tiff"}, {"file_name": "dir/figure.tiff"},
        {"file_name": ""}, {"file_name": "bad:name.tiff"},
        {"format": "png"}, {"format": ""}, {"format": 3},
        {"color_mode": "not-a-mode"}, {"compression": "not-compression"},
        {"file_name": "figure.pdf", "format": "pdf", "compression": "lzw"},
        {"transparent": "yes"}, {"transparent": 1},
        {"file_name": "figure.eps", "format": "eps", "transparent": True},
        {"max_bytes": 0}, {"max_bytes": -1}, {"max_bytes": float("nan")},
        {"max_bytes": True}, {"max_bytes": 0.5},
        {"figsize": None, "width": 1, "height": 1, "units": "furlong"},
        {"font": 3}, {"font_family": ""}, {"font_size": 0},
        {"require_embedded_fonts": "yes"}, {"line_width": -1},
        {"require_render": "yes"}, {"require_glyph_coverage": 1},
        {"max_edge_ink_fraction": -0.1}, {"max_edge_ink_fraction": 1.1},
        {"max_edge_ink_fraction": float("inf")},
    ]
    for fuzz_index in range(112):
        mutation = {}
        for _ in range(export_rng.randrange(1, 4)):
            mutation.update(copy.deepcopy(export_rng.choice(bad_config_pool)))
        variants.append(("random-config-%03d" % fuzz_index, "random_invalid_config", mutation))

    for fuzz_index, (width, height, dpi) in enumerate([
            (100000, 1, 300), (1, 100000, 300), (100000, 100000, 10),
            (50000, 50000, 72), (1e6, 1, 300), (1, 1e6, 300),
            (1000000, 1000000, 1), (20000, 20000, 300)]):
        variants.append(("pixel-limit-%02d" % fuzz_index, "pixel_limit",
                         {"figsize": [width, height], "dpi": dpi}))

    bad_scripts = [
        "this is not valid python !!!\n",
        "value = 1\n",
        "def make_figure():\n    return None\n",
        "def make_figure():\n    return {}\n",
        "def make_figure():\n    raise RuntimeError('synthetic maker failure')\n",
        "raise ImportError('synthetic import failure')\n",
        "import matplotlib.pyplot as plt\ndef make_figure():\n    fig, ax = plt.subplots()\n    fig.canvas.draw = lambda: (_ for _ in ()).throw(RuntimeError('draw failure'))\n    return fig\n",
        "import matplotlib.pyplot as plt\ndef make_figure():\n    fig, ax = plt.subplots()\n    fig.savefig = lambda *a, **k: (_ for _ in ()).throw(OSError('save failure'))\n    return fig\n",
        "import matplotlib.pyplot as plt\ndef make_figure():\n    fig, ax = plt.subplots()\n    fig.set_size_inches = lambda *a, **k: (_ for _ in ()).throw(ValueError('resize failure'))\n    return fig\n",
        "import matplotlib.pyplot as plt\ndef make_figure():\n    fig, ax = plt.subplots()\n    ax.plot([0, 1], [0, float('nan')])\n    return fig\n",
        "import matplotlib.pyplot as plt\ndef make_figure():\n    fig, ax = plt.subplots()\n    ax.plot([0, 1], [0, float('inf')])\n    return fig\n",
        "missing-script",
    ]
    for fuzz_index, source in enumerate(bad_scripts):
        variants.append(("figure-object-%02d" % fuzz_index, "figure_object_exception",
                         {"_script_index": fuzz_index}))

    output_modes = ["target-directory", "target-directory", "output-file", "output-file",
                    "preflight-directory", "preflight-directory", "readonly", "readonly"]
    for fuzz_index, mode in enumerate(output_modes):
        variants.append(("output-mode-%02d" % fuzz_index, "output_" + mode,
                         {"_output_mode": mode, "_allow_success": mode == "readonly"}))

    results = []
    for index, (name, kind, mutation) in enumerate(variants):
        config = dict(base)
        config.update({key: value for key, value in mutation.items() if not key.startswith("_")})
        config_path = work / ("requirements-%03d.json" % index)
        config_path.write_text(json.dumps(config, ensure_ascii=False), encoding="utf-8")
        out_dir = work / ("out-%03d" % index)
        case_script = script
        if "_script_index" in mutation:
            script_index = mutation["_script_index"]
            if bad_scripts[script_index] == "missing-script":
                case_script = work / "definitely-missing-figure.py"
            else:
                case_script = work / ("bad-figure-%03d.py" % script_index)
                case_script.write_text(bad_scripts[script_index], encoding="utf-8")
        mode = mutation.get("_output_mode")
        if mode == "target-directory":
            out_dir.mkdir()
            (out_dir / config["file_name"]).mkdir()
        elif mode == "output-file":
            out_dir.write_text("output directory is deliberately a file", encoding="utf-8")
        elif mode == "preflight-directory":
            out_dir.mkdir()
            (out_dir / "preflight.json").mkdir()
        elif mode == "readonly":
            out_dir.mkdir()
            os.chmod(out_dir, 0o444)
        try:
            call = call_main(export, [str(config_path), str(case_script), str(out_dir)])
        finally:
            if mode == "readonly":
                # Directories need execute/traverse permission on POSIX. 0o666
                # would leave the cleanup path itself inaccessible on Linux.
                os.chmod(out_dir, 0o755)
        preflight_path = out_dir / "preflight.json"
        try:
            if call["exception"]:
                raise ValueError("uncaught CLI exception: " + call["exception"])
            _channel, report = output_json(call)
            preflight = strict_file(preflight_path) if preflight_path.is_file() else None
            evidence = preflight if preflight is not None else report
            required_export = [item for item in evidence.get("checks") or []
                               if item.get("name") == "export_completed" and item.get("required")]
            honest_checks = bool(required_export) and all(item.get("pass") is False for item in required_export)
            honest_failure = (call["rc"] not in (0, None) and report.get("all_pass") is False
                              and evidence.get("all_pass") is False and bool(evidence.get("errors"))
                              and honest_checks)
            allow_success = bool(mutation.get("_allow_success")) or (
                mutation.get("_script_index") in (9, 10))
            if allow_success and report.get("all_pass") is True:
                ok = (call["rc"] == 0 and preflight is not None
                      and preflight.get("all_pass") is True
                      and (out_dir / config["file_name"]).is_file())
                error = None if ok else "accepted export boundary did not produce its claimed artifact"
            else:
                preflight_required = mode not in ("output-file", "preflight-directory", "readonly")
                ok = honest_failure and (preflight is not None or not preflight_required)
                if mode == "readonly" and preflight is None:
                    ok = ok and not (out_dir / config["file_name"]).exists()
                error = None if ok else "invalid export input did not yield finite honest failed JSON"
            observed = {"rc": call["rc"], "preflight_written": preflight is not None,
                        "all_pass": report.get("all_pass"), "errors": len(evidence.get("errors") or [])}
        except Exception as exc:
            ok, error = False, short(exc)
            observed = {"rc": call["rc"], "preflight_written": preflight_path.is_file(),
                        "stdout": short(call["stdout"]), "stderr": short(call["stderr"])}
        results.append(record("export-%03d-%s" % (index, name), "export", kind, ok, observed, error))
    for index, argv in enumerate(([], [str(work / "only-config.json")],
                                  [str(work / "only-config.json"), str(script)])):
        call = call_main(export, argv)
        ok = (not call["exception"] and call["rc"] not in (0, None)
              and "usage" in (call["stderr"] + call["stdout"]).lower())
        results.append(record("export-cli-%02d" % index, "export", "argparse_boundary", ok,
                              {"rc": call["rc"]}, None if ok else "incomplete export argv was accepted"))
    if (work / "escape.tiff").exists():
        results.append(record("export-path-escape-artifact", "export", "invalid_path", False,
                              {"escape_artifact": True}, "path traversal created an output artifact"))
    return results


def run_model(work):
    model = load_module("fuzz_model_benchmark", "tests/model_benchmark.py")
    package = work / "package"
    package.mkdir()
    (package / "SKILL.md").write_text("synthetic fixture\n", encoding="utf-8")
    fixture = work / "input.txt"
    fixture.write_text("synthetic\n", encoding="utf-8")
    base = {"repetitions": 1, "cases": [{
        "case_id": "fuzz", "package": "package", "input": "input.txt",
        "reference_metrics": {"value": 1.0}, "contract_fields": ["value"],
    }]}
    results = []

    raw_nonfinite = ["NaN", "Infinity", "-Infinity", "1e9999", "NaN", "-Infinity"]
    for index, token in enumerate(raw_nonfinite):
        text = json.dumps(base)
        if index < 4:
            text = text.replace('"value": 1.0', '"value": ' + token, 1)
        else:
            text = text[:-1] + ', "unused_nested": {"value": %s}}' % token
        path = work / ("nonfinite-config-%02d.json" % index)
        path.write_text(text, encoding="utf-8")
        call = call_main(model, [str(path), "--dry-run"])
        try:
            if call["exception"]:
                raise ValueError("uncaught CLI exception: " + call["exception"])
            _channel, report = output_json(call)
            ok = call["rc"] not in (0, None) and report.get("status") == "execution_failed"
            error = None if ok else "non-finite benchmark JSON was accepted"
            observed = {"rc": call["rc"], "status": report.get("status")}
        except Exception as exc:
            ok, error = False, short(exc)
            observed = {"rc": call["rc"], "stdout": short(call["stdout"]), "stderr": short(call["stderr"])}
        results.append(record("model-nan-%02d" % index, "model", "nonfinite_config", ok, observed, error))

    result_tokens = ["NaN", "Infinity", "-Infinity", "1e9999"]
    for index, token in enumerate(result_tokens):
        path = work / ("result-%02d.json" % index)
        path.write_text('{"value": %s}\n' % token, encoding="utf-8")
        try:
            metadata, result_error = model.inspect_result(str(path))
            json.dumps(metadata, allow_nan=False)
            ok = metadata.get("exists") is True and metadata.get("valid") is False and bool(result_error)
            error = None if ok else "non-finite result.json was marked valid"
            observed = {"valid": metadata.get("valid"), "error": short(result_error)}
        except Exception as exc:
            ok, error = False, "uncaught result inspection exception: " + short(exc)
            observed = {"exception": short(exc)}
        results.append(record("model-result-nan-%02d" % index, "model", "nonfinite_result", ok, observed, error))

    placeholders = ["{unknown}", "{output_file}", "{Result}", "{__class__}", "{case_id}",
                    "{result}", "{NaN}", "{path}"]
    for index, placeholder in enumerate(placeholders):
        config = copy.deepcopy(base)
        if index % 2:
            config["baseline_command"] = ["agent", "{output}"]
            config["skill_command"] = ["agent", placeholder]
        else:
            config["baseline_command"] = ["agent", placeholder]
        path = work / ("placeholder-%02d.json" % index)
        path.write_text(json.dumps(config), encoding="utf-8")
        dry_root = work / ("dry-root-%02d" % index)
        call = call_main(model, [str(path), "--dry-run", "--work-root", str(dry_root)])
        try:
            if call["exception"]:
                raise ValueError("uncaught CLI exception: " + call["exception"])
            _channel, report = output_json(call)
            ok = (call["rc"] not in (0, None) and report.get("status") == "execution_failed"
                  and "unknown command placeholder" in str(report.get("error"))
                  and not dry_root.exists())
            error = None if ok else "unknown placeholder was not rejected before execution"
            observed = {"rc": call["rc"], "status": report.get("status"),
                        "dry_root_created": dry_root.exists()}
        except Exception as exc:
            ok, error = False, short(exc)
            observed = {"rc": call["rc"], "stdout": short(call["stdout"]), "stderr": short(call["stderr"])}
        results.append(record("model-placeholder-%02d" % index, "model", "unknown_placeholder",
                              ok, observed, error))

    class Args:
        abs_tol = None
        rel_tol = None
    scoring = [{"abs_tol": float("nan")}, {"rel_tol": float("inf")},
               {"field_tolerances": {"value": float("nan")}},
               {"field_tolerances": {"value": {"rel_tol": float("-Infinity")}}}]
    # The final spelling is deliberately a string: it must also be rejected as non-finite.
    for index, options in enumerate(scoring):
        config = {"scoring": options}
        try:
            model.reference_score({"value": 1.0}, {"value": 1.0}, config, {}, Args())
            ok, error, observed = False, "non-finite scoring tolerance was accepted", {"accepted": True}
        except model.BenchmarkError as exc:
            ok, error, observed = True, None, {"rejected": True, "error": short(exc)}
        except Exception as exc:
            ok, error = False, "unexpected scoring exception: " + short(exc)
            observed = {"exception": short(exc)}
        results.append(record("model-scoring-nan-%02d" % index, "model", "nonfinite_scoring",
                              ok, observed, error))
    # Randomized dry-run schema/CLI failures.  These exercise the real parser and
    # configuration loader without launching an agent.
    model_rng = random.Random(SEED + 5)
    for index in range(60):
        config = copy.deepcopy(base)
        archetype = index % 12
        raw_text = None
        if archetype == 0:
            raw_text = '{"cases": ['
        elif archetype == 1:
            config = []
        elif archetype == 2:
            config["cases"] = []
        elif archetype == 3:
            del config["cases"][0]["package"]
        elif archetype == 4:
            del config["cases"][0]["input"]
        elif archetype == 5:
            config["cases"].append(copy.deepcopy(config["cases"][0]))
        elif archetype == 6:
            config["repetitions"] = model_rng.choice([0, 4, True, 1.5, "2"])
        elif archetype == 7:
            config["baseline_command"] = model_rng.choice(["", [], None, {}])
        elif archetype == 8:
            config["skill_command"] = model_rng.choice([[True], [float("nan")], [{}], [None]])
        elif archetype == 9:
            config["baseline_command"] = ["agent", "{unknown_%d}" % index]
        elif archetype == 10:
            config["cases"][0]["contract_fields"] = ["value", "value"]
        else:
            config["cases"][0]["reference_metrics"] = model_rng.choice([[], "not-an-object", 3])
        path = work / ("random-invalid-config-%02d.json" % index)
        path.write_text(raw_text if raw_text is not None else json.dumps(config), encoding="utf-8")
        call = call_main(model, [str(path), "--dry-run"])
        try:
            if call["exception"]:
                raise ValueError("uncaught CLI exception: " + call["exception"])
            _channel, report = output_json(call)
            ok = call["rc"] not in (0, None) and report.get("status") == "execution_failed"
            error = None if ok else "malformed benchmark config was accepted"
            observed = {"rc": call["rc"], "status": report.get("status")}
        except Exception as exc:
            ok, error, observed = False, short(exc), {"rc": call["rc"], "stdout": short(call["stdout"])}
        results.append(record("model-random-config-%02d" % index, "model", "random_invalid_config",
                              ok, observed, error))

    for index in range(4):
        path = work / ("missing-config-%02d.json" % index)
        call = call_main(model, [str(path), "--dry-run"])
        try:
            _channel, report = output_json(call)
            ok = (not call["exception"] and call["rc"] not in (0, None)
                  and report.get("status") == "execution_failed")
            observed = {"rc": call["rc"], "status": report.get("status")}
            error = None if ok else "missing benchmark file was accepted"
        except Exception as exc:
            ok, error, observed = False, short(exc), {"rc": call["rc"]}
        results.append(record("model-missing-config-%02d" % index, "model", "missing_config",
                              ok, observed, error))

    write_result = "from pathlib import Path; import sys; Path(sys.argv[1], 'result.json').write_text(%r, encoding='utf-8')"
    output_as_file = ("import os, sys; from pathlib import Path; p=Path(sys.argv[1]); "
                      "os.rmdir(p); p.write_text('deliberately not a directory', encoding='utf-8')")
    for index in range(40):
        config = copy.deepcopy(base)
        archetype = index % 8
        expected_status = "execution_failed"
        expected_stage = None
        command = [sys.executable, "-c", "pass"]
        timeout = "0.2"
        if archetype == 0:
            command = [sys.executable, "-c", "import sys; sys.exit(%d)" % (index + 2)]
            expected_stage = "command"
        elif archetype == 1:
            command = [str(work / ("missing-agent-%d" % index))]
            expected_status, expected_stage = "model_unavailable", "command_start"
        elif archetype == 2:
            command = [sys.executable, "-c", "import time; time.sleep(5)"]
            expected_stage, timeout = "command", "0.05"
        elif archetype == 3:
            expected_stage = "result_json"
        elif archetype == 4:
            command = [sys.executable, "-c", write_result % "{not-json", "{output}"]
            expected_stage = "result_json"
        elif archetype == 5:
            token = ["NaN", "Infinity", "-Infinity", "1e9999"][index % 4]
            command = [sys.executable, "-c", write_result % ('{"value": %s}' % token), "{output}"]
            expected_stage = "result_json"
        elif archetype == 6:
            command = [sys.executable, "-c", output_as_file, "{output}"]
            expected_stage = "result_json"
        else:
            config["cases"][0]["input"] = "definitely-missing-input.txt"
            expected_stage = "preparation"
        secret = "sk-abcdefgh12345"
        if index % 5 == 0:
            config["cases"][0]["case_id"] = "fuzz-" + secret
            config["cases"][0]["api_key"] = secret
            config["unused_nested"] = {"access_token": "token-value-123456"}
        config["baseline_command"] = command
        config["skill_command"] = command
        path = work / ("execution-config-%02d.json" % index)
        path.write_text(json.dumps(config), encoding="utf-8")
        actual_root = work / ("actual-root-%02d" % index)
        call = call_main(model, [str(path), "--work-root", str(actual_root), "--timeout", timeout])
        try:
            if call["exception"]:
                raise ValueError("uncaught CLI exception: " + call["exception"])
            _channel, report = output_json(call)
            runs = report["cases"][0]["runs"]
            ok = (call["rc"] not in (0, None) and len(runs) == 2
                  and all(run.get("status") == expected_status for run in runs)
                  and all(expected_stage is None or run.get("error_stage") == expected_stage for run in runs))
            if index % 5 == 0:
                ok = ok and secret not in json.dumps(report, ensure_ascii=False)
            error = None if ok else "agent failure/exit/timeout/output state was not reported honestly"
            observed = {"rc": call["rc"], "statuses": [run.get("status") for run in runs],
                        "stages": [run.get("error_stage") for run in runs],
                        "exit_codes": [run.get("exit_code") for run in runs]}
        except Exception as exc:
            ok, error, observed = False, short(exc), {"rc": call["rc"], "stdout": short(call["stdout"])}
        results.append(record("model-execution-%02d" % index, "model", "real_command_boundary",
                              ok, observed, error))

    # Framework output/work-root failures and argparse boundaries are distinct
    # from agent failures and must use their documented nonzero/JSON channels.
    for index in range(4):
        path = work / ("framework-config-%02d.json" % index)
        path.write_text(json.dumps(base), encoding="utf-8")
        if index < 2:
            bad_output = work / ("report-directory-%02d" % index)
            bad_output.mkdir()
            argv = [str(path), "--dry-run", "--output", str(bad_output)]
        else:
            bad_root = work / ("work-root-file-%02d" % index)
            bad_root.write_text("not a directory", encoding="utf-8")
            argv = [str(path), "--work-root", str(bad_root)]
        call = call_main(model, argv)
        try:
            _channel, report = output_json(call)
            ok = (not call["exception"] and call["rc"] not in (0, None)
                  and report.get("status") == "execution_failed")
            observed = {"rc": call["rc"], "status": report.get("status")}
            error = None if ok else "framework path failure was not honestly rejected"
        except Exception as exc:
            ok, error, observed = False, short(exc), {"rc": call["rc"]}
        results.append(record("model-framework-path-%02d" % index, "model", "framework_output_path",
                              ok, observed, error))

    valid_path = work / "argparse-config.json"
    valid_path.write_text(json.dumps(base), encoding="utf-8")
    cli_variants = [[], [str(valid_path), "--timeout", "0"],
                    [str(valid_path), "--timeout", "NaN"],
                    [str(valid_path), "--repetitions", "0"],
                    [str(valid_path), "--repetitions", "4"],
                    [str(valid_path), "--unknown-option"]]
    for index, argv in enumerate(cli_variants):
        call = call_main(model, argv)
        ok = (not call["exception"] and call["rc"] not in (0, None)
              and "usage" in (call["stderr"] + call["stdout"]).lower())
        results.append(record("model-cli-%02d" % index, "model", "argparse_boundary", ok,
                              {"rc": call["rc"]}, None if ok else "invalid model CLI argv was accepted"))

    secret_samples = [
        {"api_key": "sk-abcdefgh12345"}, {"nested": {"access_token": "abc123456789"}},
        {"Authorization": "Bearer abcdefghijklmnop"}, {"password": "p@ssword123"},
        {"text": "access_token=abc123456789"}, {"text": "github_pat_abcdefghijkl"},
        {"private_key": "-----BEGIN PRIVATE KEY-----\nabc\n-----END PRIVATE KEY-----"},
        ["sk-abcdefgh12345", {"authToken": "abcdef123456"}],
    ]
    for index, sample in enumerate(secret_samples):
        cleaned = model.sanitize(sample)
        encoded = json.dumps(cleaned, ensure_ascii=False)
        original = json.dumps(sample, ensure_ascii=False)
        secrets = re.findall(r"sk-[A-Za-z0-9_-]{8,}|github_pat_[A-Za-z0-9_]{12,}|Bearer\s+[A-Za-z0-9._~+/-]+", original)
        ok = "<redacted>" in encoded and all(token not in encoded for token in secrets)
        results.append(record("model-secret-%02d" % index, "model", "secret_redaction", ok,
                              {"redacted": "<redacted>" in encoded},
                              None if ok else "secret-like field/text was not redacted"))
    return results


WORKERS = {"csv": run_csv, "svg": run_svg, "pptx": run_pptx,
           "export": run_export, "model": run_model}


def worker_main(family, work_root):
    work = Path(work_root).resolve() / family
    work.mkdir(parents=True, exist_ok=True)
    cases = WORKERS[family](work)
    text = json.dumps({"family": family, "cases": cases}, ensure_ascii=False,
                      allow_nan=False, separators=(",", ":"))
    sys.stdout.write(text + "\n")
    return 0


def parent_main(full=False):
    started = time.perf_counter()
    all_cases = []
    worker_errors = []
    family_timings = {}
    with tempfile.TemporaryDirectory(prefix="buct-p2-fuzz-") as temporary:
        temp_root = Path(temporary).resolve()
        env = os.environ.copy()
        env.update({"PYTHONDONTWRITEBYTECODE": "1", "PYTHONHASHSEED": "0",
                    "MPLCONFIGDIR": str(temp_root / "matplotlib-config")})
        for family in FAMILIES:
            elapsed = time.perf_counter() - started
            remaining = GLOBAL_TIMEOUT - elapsed
            if remaining <= 0.5:
                worker_errors.append(record("worker-" + family, family, "worker_timeout", False,
                                            {"remaining_seconds": round(remaining, 3)},
                                            "global fuzz time budget exhausted", distorted=False))
                continue
            timeout = min(FAMILY_TIMEOUTS[family], remaining)
            family_started = time.perf_counter()
            command = [sys.executable, "-B", "-X", "utf8", str(Path(__file__).resolve()),
                       "--worker", family, "--work-root", str(temp_root)]
            try:
                completed = subprocess.run(command, cwd=str(temp_root), env=env,
                                           stdin=subprocess.DEVNULL, capture_output=True,
                                           text=True, encoding="utf-8", errors="replace",
                                           timeout=timeout, check=False, shell=False)
                if completed.returncode != 0:
                    raise ValueError("worker rc=%s stderr=%s" %
                                     (completed.returncode, short(completed.stderr, 4000)))
                payload = strict_json(completed.stdout)
                cases = payload.get("cases")
                if payload.get("family") != family or not isinstance(cases, list):
                    raise ValueError("worker returned an invalid family/cases payload")
                for case in cases:
                    assert_finite(case)
                    if case.get("family") != family or not isinstance(case.get("ok"), bool):
                        raise ValueError("worker returned an invalid case record")
                all_cases.extend(cases)
            except subprocess.TimeoutExpired:
                worker_errors.append(record("worker-" + family, family, "worker_timeout", False,
                                            {"timeout_seconds": timeout},
                                            "family exceeded its hard subprocess timeout", distorted=False))
            except Exception as exc:
                worker_errors.append(record("worker-" + family, family, "worker_crash_or_protocol", False,
                                            {"timeout_seconds": timeout}, short(exc, 4000), distorted=False))
            finally:
                family_timings[family] = round(time.perf_counter() - family_started, 3)

    elapsed = time.perf_counter() - started
    all_cases.extend(worker_errors)
    failures = [{"id": case["id"], "family": case["family"], "kind": case["kind"],
                 "error": case.get("error") or "case failed", "observed": case.get("observed")}
                for case in all_cases if not case.get("ok")]
    distorted_count = sum(bool(case.get("distorted")) for case in all_cases)
    family_checks = {}
    kind_summary = {}
    for family in FAMILIES:
        selected = [case for case in all_cases if case.get("family") == family]
        family_checks[family] = {
            "cases": len(selected),
            "distorted": sum(bool(case.get("distorted")) for case in selected),
            "failed": sum(not case.get("ok") for case in selected),
            "seconds": family_timings.get(family),
            "timeout_seconds": FAMILY_TIMEOUTS[family],
        }
        kinds = {}
        for case in selected:
            row = kinds.setdefault(case.get("kind"), {"cases": 0, "failed": 0})
            row["cases"] += 1
            row["failed"] += not case.get("ok")
        kind_summary[family] = kinds
    coverage = {
        "csv_quotes_encodings_delimiters_multiline_extremes": family_checks["csv"]["distorted"] >= 380,
        "svg_xml_nodes_ids_cycles_hidden_transforms_external": family_checks["svg"]["distorted"] >= 260,
        "pptx_relationships_workbooks_formulas_caches_random_combos": family_checks["pptx"]["distorted"] >= 190,
        "export_paths_pixels_invalid_configs_figure_objects": family_checks["export"]["distorted"] >= 160,
        "model_commands_timeouts_exit_codes_output_and_secrets": family_checks["model"]["distorted"] >= 120,
    }
    checks = {
        "seed": SEED,
        "synthetic_only": True,
        "network_used": False,
        "formal_inputs_used": False,
        "package_directories_written": False,
        "temporary_outputs_only": True,
        "elapsed_seconds": round(elapsed, 3),
        "global_timeout_seconds": GLOBAL_TIMEOUT,
        "within_global_timeout": elapsed <= GLOBAL_TIMEOUT,
        "case_count": len(all_cases),
        "distorted_case_count": distorted_count,
        "minimum_distorted_cases": MIN_DISTORTED_CASES,
        "at_least_1000_distorted_cases": distorted_count >= MIN_DISTORTED_CASES,
        "coverage": coverage,
        "families": family_checks,
        "kinds": kind_summary,
        "case_records_included": bool(full),
    }
    if elapsed > GLOBAL_TIMEOUT:
        failures.append({"id": "runtime-budget", "family": "harness", "kind": "timeout",
                         "error": "fuzz run exceeded global timeout", "observed": {"elapsed_seconds": elapsed}})
    if distorted_count < MIN_DISTORTED_CASES:
        failures.append({"id": "case-count", "family": "harness", "kind": "coverage",
                         "error": "fewer than 1000 distorted cases completed", "observed": {"count": distorted_count}})
    for name, passed in coverage.items():
        if not passed:
            failures.append({"id": "coverage-" + name, "family": "harness", "kind": "coverage",
                             "error": "required fuzz coverage was not completed", "observed": {"check": name}})
    report = {"ok": not failures, "checks": checks, "failures": failures}
    if full:
        report["cases"] = all_cases
    sys.stdout.write(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n")
    return 0 if report["ok"] else 1


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) == 4 and argv[0] == "--worker" and argv[2] == "--work-root" and argv[1] in WORKERS:
        return worker_main(argv[1], argv[3])
    if argv == ["--full"]:
        return parent_main(full=True)
    if argv:
        sys.stderr.write("usage: python -B tests/fuzz_robustness.py [--full]\n")
        return 2
    return parent_main(full=False)


if __name__ == "__main__":
    sys.exit(main())
