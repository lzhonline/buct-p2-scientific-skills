#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Synthetic regression tests for the three BUCT Period-2 PPT packages.

No official cases or scientific claims are used. The tests exercise plan-level
structure only; all_pass is never treated as scientific or visual validation.
"""
from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SUBMISSIONS = ROOT / "submissions"
PACKAGES = ("ppt-c7b80f0d", "ppt-6ad93034", "ppt-710fbc72")
BASE_SLIDES = SUBMISSIONS / PACKAGES[0] / "scripts" / "slidetool.py"
AGENT_SCRIPTS = SUBMISSIONS / "agent-6aefb2fd" / "scripts"


def load_module(package):
    path = SUBMISSIONS / package / "scripts" / "evidence_map.py"
    spec = importlib.util.spec_from_file_location(package.replace("-", "_") + "_evidence_map", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def valid_plan():
    return {
        "meta": {
            "title": "Synthetic PPT plan", "audience": "test", "duration_min": 4,
            "slide_count": 2, "max_slides": 3, "version": "v1",
        },
        "change_records": [{"version": "v1", "action": "synthetic_fixture"}],
        "slides": [
            {
                "id": "context-01", "type": "content", "layout": "Title and Content",
                "title": "Synthetic context", "bullets": ["Visible context"],
                "claim": "A synthetic context claim",
                "sources": [{"source": "paper.pdf", "locator": "PDF p.1, Introduction, Section 1"}],
                "notes": "Explain the fixture purpose and give a verbal transition.",
            },
            {
                "id": "result-01", "type": "content", "layout": "Title and Content",
                "title": "Synthetic result", "bullets": ["Visible result"],
                "claim": "A synthetic result claim",
                "sources": [{"source": "paper.pdf", "locator": "PDF p.4, Results, Fig.2"},
                            {"source": "data.csv", "locator": "data.csv#series=B"}],
                "figure": {"path": "figure.png", "origin": "paper_figure",
                            "caption": "Synthetic paper Fig.2"},
                "notes": "Point to the comparison without reading the visible result.",
            },
        ],
        "qa": [],
    }


class EvidenceMapTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.modules = {package: load_module(package) for package in PACKAGES}

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="audit_buct_ppt_")
        self.work = Path(self.temp.name)
        for name in ("paper.pdf", "data.csv", "figure.png"):
            (self.work / name).write_text("synthetic fixture\n", encoding="utf-8")

    def tearDown(self):
        self.temp.cleanup()

    def write_plan(self, name, plan):
        path = self.work / name
        path.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
        return path

    def test_valid_plan_direct_api_and_cli_for_each_package(self):
        plan_path = self.write_plan("valid.json", valid_plan())
        for package, module in self.modules.items():
            with self.subTest(package=package, mode="api"):
                report = module.validate_plan(valid_plan(), root=str(self.work), plan_path=str(plan_path))
                self.assertTrue(report["all_pass"], report)
                self.assertEqual(report["summary"]["slide_count"], 2)
                self.assertEqual(report["summary"]["source_count"], 3)
                self.assertEqual([s["id"] for s in report["slides"]], ["context-01", "result-01"])
                self.assertEqual(report["slides"][1]["claim"], "A synthetic result claim")
                self.assertTrue(all(source["exists"] for slide in report["slides"]
                                    for source in slide["sources"]))
                self.assertTrue(report["slides"][1]["figure"]["exists"])
                self.assertFalse(report["scientific_content_verified"])
            with self.subTest(package=package, mode="cli-valid"):
                script = SUBMISSIONS / package / "scripts" / "evidence_map.py"
                output = self.work / (package + "-evidence.json")
                proc = subprocess.run(
                    [sys.executable, "-B", str(script), "validate", "--plan", str(plan_path),
                     "--root", str(self.work), "--out", str(output)],
                    capture_output=True, text=True, encoding="utf-8", errors="replace")
                self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
                written = json.loads(output.read_text(encoding="utf-8"))
                self.assertTrue(written["all_pass"])
                self.assertFalse(written["scientific_content_verified"])

    def test_invalid_plan_detects_every_required_failure_class(self):
        bad = valid_plan()
        bad["slides"][1]["id"] = bad["slides"][0]["id"]
        bad["slides"][0]["claim"] = ""
        bad["slides"][0]["sources"] = [
            {"source": "paper.pdf", "locator": "p.1"},
            {"source": "paper.pdf", "locator": "p.1"},
            {"source": "", "locator": ""},
            {"source": "paper.pdf", "locator": "unspecified somewhere"},
        ]
        bad["slides"][0]["notes"] = "Visible context"
        bad["slides"][0]["figure"] = {}
        bad["slides"][1]["sources"] = [{"source": "missing.pdf", "locator": "Discussion Section 4"}]
        bad["slides"][1]["figure"]["path"] = "missing.png"
        bad["meta"].pop("version")
        bad["meta"]["slide_count"] = 3
        bad["meta"]["max_slides"] = 1
        bad["change_records"] = "not-an-array"
        plan_path = self.write_plan("invalid.json", bad)
        expected = {"stable_ids", "claims", "sources", "locators", "source_files",
                    "figures", "notes", "version", "slide_count"}
        for package, module in self.modules.items():
            with self.subTest(package=package, mode="api-invalid"):
                report = module.validate_plan(bad, root=str(self.work))
                self.assertFalse(report["all_pass"])
                actual = {error["check"] for error in report["errors"]}
                self.assertTrue(expected <= actual, (expected - actual, report))
                self.assertTrue(report["slides"][0]["notes_exactly_repeat_body"])
                self.assertFalse(report["checks"]["locators"]["pass"])
                self.assertTrue(any("figure path is missing" in error["message"]
                                    for error in report["checks"]["figures"]["errors"]))
                self.assertFalse(report["scientific_content_verified"])
            with self.subTest(package=package, mode="cli-invalid"):
                script = SUBMISSIONS / package / "scripts" / "evidence_map.py"
                output = self.work / (package + "-invalid-evidence.json")
                proc = subprocess.run(
                    [sys.executable, "-B", str(script), "validate", "--plan", str(plan_path),
                     "--root", str(self.work), "--out", str(output)],
                    capture_output=True, text=True, encoding="utf-8", errors="replace")
                self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
                self.assertFalse(json.loads(output.read_text(encoding="utf-8"))["all_pass"])

    def test_existing_evidence_alias_and_explicit_schematic_are_compatible(self):
        plan = valid_plan()
        plan["slides"] = [plan["slides"][1]]
        slide = plan["slides"][0]
        slide["slide_id"] = slide.pop("id")
        slide["evidence"] = [{"source": "paper.pdf", "locator": "PDF p.3, Methods, Section 2"}]
        slide.pop("sources")
        slide["figure"] = {"path": "figure.png", "origin": "schematic",
                            "caption": "机制示意图，不是实验结果"}
        plan["meta"]["slide_count"] = 1
        plan["version"] = plan["meta"].pop("version")
        for package, module in self.modules.items():
            with self.subTest(package=package):
                report = module.validate_plan(plan, root=str(self.work))
                self.assertTrue(report["all_pass"], report)
                self.assertEqual(report["slides"][0]["id"], "result-01")
                self.assertIn("section", report["slides"][0]["sources"][0]["locator_kinds"])

    def test_dual_source_aliases_match_and_drift_is_rejected(self):
        plan = valid_plan()
        for slide in plan["slides"]:
            slide["evidence"] = copy.deepcopy(slide["sources"])
        for package, module in self.modules.items():
            with self.subTest(package=package, mode="matching-aliases"):
                self.assertTrue(module.validate_plan(plan, root=str(self.work))["all_pass"])
        plan["slides"][0]["evidence"][0]["locator"] = "PDF p.9, Discussion"
        for package, module in self.modules.items():
            with self.subTest(package=package, mode="alias-drift"):
                report = module.validate_plan(plan, root=str(self.work))
                self.assertFalse(report["all_pass"])
                self.assertTrue(any("aliases differ" in error["message"]
                                    for error in report["checks"]["sources"]["errors"]))

    def test_missing_root_is_cli_input_error_and_selftests_pass(self):
        plan_path = self.write_plan("root.json", valid_plan())
        for package, module in self.modules.items():
            with self.subTest(package=package, mode="self-test"):
                self.assertEqual(module._self_test(), 0)
            with self.subTest(package=package, mode="bad-root"):
                script = SUBMISSIONS / package / "scripts" / "evidence_map.py"
                proc = subprocess.run(
                    [sys.executable, "-B", str(script), "validate", "--plan", str(plan_path),
                     "--root", str(self.work / "absent"), "--out", str(self.work / "unused.json")],
                    capture_output=True, text=True, encoding="utf-8", errors="replace")
                self.assertEqual(proc.returncode, 2)
                self.assertIn("root is not a directory", proc.stderr)


class PackageIntegrityTests(unittest.TestCase):
    def test_inherited_scripts_have_required_hashes(self):
        base_slide_hash = digest(BASE_SLIDES)
        for package in PACKAGES:
            scripts = SUBMISSIONS / package / "scripts"
            with self.subTest(package=package, script="slidetool.py"):
                self.assertEqual(digest(scripts / "slidetool.py"), base_slide_hash)
            for name in ("verify_contract.py", "finalize_result.py"):
                with self.subTest(package=package, script=name):
                    self.assertEqual(digest(scripts / name), digest(AGENT_SCRIPTS / name))

    def test_evidence_scripts_identical_and_packages_are_text_only(self):
        expected = {
            "SKILL.md", "README.md", "SUBMISSION.md", "GITHUB_URL.txt", "examples/minimal_example.md",
            "scripts/evidence_map.py", "scripts/slidetool.py",
            "scripts/verify_contract.py", "scripts/finalize_result.py",
        }
        evidence_hashes = []
        for package in PACKAGES:
            root = SUBMISSIONS / package
            files = {path.relative_to(root).as_posix() for path in root.rglob("*") if path.is_file()}
            self.assertEqual(files, expected)
            for relative in files:
                raw = (root / relative).read_bytes()
                self.assertNotIn(b"\x00", raw, relative)
                raw.decode("utf-8")
            evidence_hashes.append(digest(root / "scripts" / "evidence_map.py"))
        self.assertEqual(len(set(evidence_hashes)), 1)

    def test_slide_engine_self_test_for_each_package(self):
        for package in PACKAGES:
            script = SUBMISSIONS / package / "scripts" / "slidetool.py"
            with self.subTest(package=package):
                proc = subprocess.run([sys.executable, "-B", str(script), "--self-test"],
                                      capture_output=True, text=True, encoding="utf-8", errors="replace",
                                      timeout=240)
                self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
                self.assertIn("SELF-TEST PASSED", proc.stdout)

    def test_documentation_has_topic_specific_workflows(self):
        required = {
            "ppt-c7b80f0d": ("主线", "论文", "示意图", "claim", "页码"),
            "ppt-6ad93034": ("局部", "diff", "回退", "chart", "workbook"),
            "ppt-710fbc72": ("master", "placeholder", "字体", "等比", "渲染"),
        }
        docs = ("SKILL.md", "README.md", "SUBMISSION.md", "examples/minimal_example.md")
        for package, terms in required.items():
            combined = "\n".join((SUBMISSIONS / package / name).read_text(encoding="utf-8") for name in docs)
            for term in terms + ("native_chart_checks", "openpyxl", "data_only=True", "data_only=False",
                                 "contact_sheet.png", "render.json", "pptx_sha256", "unexecuted"):
                with self.subTest(package=package, term=term):
                    self.assertIn(term, combined)
            for other in PACKAGES:
                if other <= package:
                    continue
                for name in docs:
                    self.assertNotEqual((SUBMISSIONS / package / name).read_bytes(),
                                        (SUBMISSIONS / other / name).read_bytes(), (package, other, name))


if __name__ == "__main__":
    unittest.main(verbosity=2)
