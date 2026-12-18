#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Synthetic regression tests for the three BUCT Period-2 PPT packages.

No official cases or scientific claims are used. Structure/path checks and real
source-text extraction are tested independently. Textual support, all_pass, and
narrative page mapping are never treated as scientific or visual validation.
"""
from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SUBMISSIONS = ROOT / "submissions"
PACKAGES = ("ppt-c7b80f0d", "ppt-6ad93034", "ppt-710fbc72")
BASE_SLIDES = SUBMISSIONS / PACKAGES[0] / "scripts" / "slidetool.py"
AGENT_SCRIPTS = SUBMISSIONS / "agent-6aefb2fd" / "scripts"
PDFTOTEXT_AVAILABLE = shutil.which("pdftotext") is not None
MATPLOTLIB_AVAILABLE = importlib.util.find_spec("matplotlib") is not None


def load_module(package):
    path = SUBMISSIONS / package / "scripts" / "evidence_map.py"
    spec = importlib.util.spec_from_file_location(package.replace("-", "_") + "_evidence_map", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def valid_plan():
    """Legacy structure-only fixture; deliberately has no content anchors."""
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


def anchored_plan(source="evidence.txt", page=1, quote="Response was 12.5 units.",
                  numbers=None, include_ids=True):
    locator = "p.%d Results" % page
    if include_ids:
        locator += " Fig.2 Table 1"
    entry = {
        "source": source, "page": page, "locator": locator,
        "evidence_quote": quote,
        "expected_numbers": [12.5] if numbers is None else numbers,
    }
    if include_ids:
        entry.update({"figure": "Fig.2", "table": "Table 1"})
    return {
        "evidence_requirements": {"source_content": "required"},
        "meta": {"title": "Anchored synthetic plan", "audience": "test",
                 "duration_min": 2, "slide_count": 1, "max_slides": 2, "version": "v2"},
        "change_records": [{"version": "v2", "action": "source_content_fixture"}],
        "slides": [{
            "id": "result-01", "type": "content", "layout": "Title and Content",
            "title": "Synthetic anchored result", "bullets": ["Visible fixture result"],
            "claim": quote,
            "sources": [entry],
            "notes": "Explain that this is a textual-support fixture, not a scientific finding.",
        }],
        "qa": [],
    }


def narrative_plan(anchored=True):
    plan = {
        "evidence_requirements": {"source_content": "required"},
        "meta": {"title": "Narrative fixture", "audience": "test", "duration_min": 5,
                 "slide_count": 5, "max_slides": 5, "version": "n1"},
        "change_records": [],
        "slides": [],
        "narrative_checks": {
            "paper_to_ppt": True,
            "page_map": {
                "problem": ["p"], "method": ["m"], "results": ["r"],
                "limitations": ["l"], "conclusion": ["c"],
            },
        },
        "qa": [],
    }
    for index, slide_id in enumerate(("p", "m", "r", "l", "c"), 1):
        source = {"source": "evidence.txt", "locator": "p.1 Results"}
        if anchored:
            source.update({"page": 1, "evidence_quote": "Response was 12.5 units.",
                           "expected_numbers": [12.5]})
        plan["slides"].append({
            "id": slide_id, "type": "content", "layout": "Title and Content",
            "title": "Synthetic step %d" % index, "bullets": ["Fixture step %d" % index],
            "claim": "Response was 12.5 units.", "sources": [source],
            "notes": "Unique transition and limitation for fixture step %d." % index,
        })
    if not anchored:
        plan.pop("evidence_requirements")
    return plan


def make_two_page_pdf(path):
    """Create a real two-page PDF; no handwritten PDF or pdftotext output mock."""
    import matplotlib
    matplotlib.use("Agg", force=True)
    import matplotlib.pyplot as plt
    from matplotlib.backends.backend_pdf import PdfPages

    pages = (
        ("Synthetic Methods", "The fixture method is described on page one."),
        ("Synthetic Results", "Response was 12.5 units.",
         "Fig. 2 Synthetic response.", "Table 1 Synthetic values."),
    )
    with PdfPages(str(path)) as pdf:
        for lines in pages:
            figure = plt.figure(figsize=(8.27, 11.69))
            figure.text(0.08, 0.92, "\n".join(lines), fontsize=14,
                        family="DejaVu Sans", va="top")
            pdf.savefig(figure)
            plt.close(figure)


class EvidenceMapTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.modules = {package: load_module(package) for package in PACKAGES}

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="audit_buct_ppt_")
        self.work = Path(self.temp.name)
        for name in ("paper.pdf", "data.csv", "figure.png"):
            (self.work / name).write_text("synthetic fixture\n", encoding="utf-8")
        self.source_text = (
            "Synthetic Results\nResponse was 12.5 units.\n"
            "Fig. 2 Synthetic response.\nTable 1 Synthetic values.\n"
        )
        (self.work / "evidence.txt").write_text(self.source_text, encoding="utf-8")
        (self.work / "evidence.md").write_text("# Results\n\n" + self.source_text, encoding="utf-8")
        (self.work / "evidence.json").write_text(json.dumps({
            "section": "Synthetic Results", "quote": "Response was 12.5 units.",
            "figure": "Fig. 2 Synthetic response.", "table": "Table 1 Synthetic values.",
        }, ensure_ascii=False), encoding="utf-8")

    def tearDown(self):
        self.temp.cleanup()

    def write_plan(self, name, plan):
        path = self.work / name
        path.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
        return path

    def assert_error_code(self, report, code):
        self.assertTrue(any(error.get("code") == code for error in report["errors"]),
                        (code, report["errors"]))

    def test_valid_plan_direct_api_and_cli_for_each_package(self):
        plan_path = self.write_plan("valid.json", valid_plan())
        for package, module in self.modules.items():
            with self.subTest(package=package, mode="api"):
                report = module.validate_plan(valid_plan(), root=str(self.work), plan_path=str(plan_path))
                self.assertTrue(report["all_pass"], report)
                self.assertEqual(report["validation_status"], "legacy_structure_only")
                self.assertTrue(report["warnings"])
                self.assertEqual(report["summary"]["slide_count"], 2)
                self.assertEqual(report["summary"]["source_count"], 3)
                self.assertEqual([s["id"] for s in report["slides"]], ["context-01", "result-01"])
                self.assertEqual(report["slides"][1]["claim"], "A synthetic result claim")
                self.assertEqual(report["slides"][1]["claim_status"], "unverified")
                self.assertTrue(all(source["exists"] for slide in report["slides"]
                                    for source in slide["sources"]))
                self.assertTrue(report["slides"][1]["figure"]["exists"])
                self.assertFalse(report["source_content_verified"])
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
                self.assertEqual(written["verification_mode"], "legacy_structure_only")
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

    def test_direct_txt_md_json_content_verification(self):
        for package, module in self.modules.items():
            for extension in ("txt", "md", "json"):
                with self.subTest(package=package, extension=extension):
                    plan = anchored_plan(source="evidence." + extension)
                    if extension == "md":
                        # Claim-level anchors are accepted and inherited by a source.
                        claim = {"text": plan["slides"][0]["claim"],
                                 "evidence_quote": "Response was 12.5 units.",
                                 "expected_numbers": [12.5]}
                        plan["slides"][0]["claim"] = claim
                        for key in ("evidence_quote", "expected_numbers"):
                            plan["slides"][0]["sources"][0].pop(key)
                    report = module.validate_plan(plan, root=str(self.work))
                    self.assertTrue(report["all_pass"], report)
                    self.assertTrue(report["source_content_verified"])
                    self.assertEqual(report["validation_status"], "pass")
                    self.assertEqual(report["slides"][0]["claim_status"], "textually_supported")
                    content = report["slides"][0]["sources"][0]["content_verification"]
                    self.assertEqual(content["status"], "anchors_verified")
                    self.assertEqual(content["semantic_entailment"], "unverified")
                    self.assertTrue(content["executed"])
                    self.assertFalse(report["scientific_content_verified"])

    def test_txt_wrong_page_missing_quote_and_wrong_number_are_distinct(self):
        cases = (
            ("wrong-page", anchored_plan(page=2), "page_mismatch"),
            ("missing-quote", anchored_plan(quote="This quote is absent."), "quote_not_found"),
            ("wrong-number", anchored_plan(numbers=[99]), "expected_numbers_missing"),
        )
        for package, module in self.modules.items():
            for mode, plan, code in cases:
                with self.subTest(package=package, mode=mode):
                    report = module.validate_plan(plan, root=str(self.work))
                    self.assertFalse(report["all_pass"], report)
                    self.assert_error_code(report, code)
                    self.assertFalse(report["source_content_verified"])
                    self.assertIn(report["slides"][0]["claim_status"],
                                  ("unsupported", "partially_textually_supported"))
                    self.assertFalse(report["scientific_content_verified"])

    def test_expected_number_uses_numeric_tokens_not_substrings(self):
        (self.work / "ten.txt").write_text("Synthetic response 10 units.\n", encoding="utf-8")
        plan = anchored_plan(source="ten.txt", quote="Synthetic response 10 units.",
                             numbers=[1], include_ids=False)
        for package, module in self.modules.items():
            with self.subTest(package=package):
                report = module.validate_plan(plan, root=str(self.work))
                self.assertFalse(report["all_pass"], report)
                self.assert_error_code(report, "expected_numbers_missing")
                check = report["slides"][0]["sources"][0]["content_verification"]["checks"]
                self.assertEqual(check["expected_numbers"][0]["matched_tokens"], [])
        plan["slides"][0]["sources"][0]["expected_numbers"] = [10]
        for package, module in self.modules.items():
            with self.subTest(package=package, mode="exact-token"):
                self.assertTrue(module.validate_plan(plan, root=str(self.work))["all_pass"])

    def test_anchor_pass_is_not_claim_support_without_same_page_claim_text(self):
        for package, module in self.modules.items():
            with self.subTest(package=package, mode="unrelated-anchors"):
                plan = anchored_plan()
                plan["slides"][0]["claim"] = "Treatment improves survival"
                report = module.validate_plan(plan, root=str(self.work))
                self.assertFalse(report["all_pass"], report)
                self.assertTrue(report["source_content_verified"])
                self.assertTrue(report["anchors_verified"])
                self.assertFalse(report["textual_support_verified"])
                self.assertEqual(report["slides"][0]["claim_status"],
                                 "anchors_verified_semantics_unverified")
                self.assertEqual(report["semantic_entailment"], "unverified")
                self.assertEqual(report["slides"][0]["claim_verification"]["semantic_entailment"],
                                 "unverified")
                self.assert_error_code(report, "required_evidence_unverified")
            with self.subTest(package=package, mode="explicit-claim-quote"):
                (self.work / "claim.txt").write_text(
                    self.source_text + "Treatment response was reported.\n", encoding="utf-8")
                plan = anchored_plan(source="claim.txt")
                plan["slides"][0]["claim"] = "Treatment response was reported."
                plan["slides"][0]["sources"][0]["claim_quote"] = "Treatment response was reported."
                report = module.validate_plan(plan, root=str(self.work))
                self.assertTrue(report["all_pass"], report)
                self.assertEqual(report["slides"][0]["claim_status"], "textually_supported")
                self.assertEqual(report["semantic_entailment"], "unverified")
            with self.subTest(package=package, mode="claim-quote-wrong-page"):
                (self.work / "pages.txt").write_text(
                    self.source_text + "\fTreatment response was reported.\n", encoding="utf-8")
                plan = anchored_plan(source="pages.txt")
                plan["slides"][0]["claim"] = "Treatment response was reported."
                plan["slides"][0]["sources"][0]["claim_quote"] = "Treatment response was reported."
                report = module.validate_plan(plan, root=str(self.work))
                self.assertFalse(report["all_pass"], report)
                self.assert_error_code(report, "page_mismatch")
                self.assertNotEqual(report["slides"][0]["claim_status"], "textually_supported")

    def test_explicit_negation_mismatch_fails_even_when_other_anchors_pass(self):
        (self.work / "negated.txt").write_text(
            "Treatment did not improve survival.\n" + self.source_text, encoding="utf-8")
        for package, module in self.modules.items():
            with self.subTest(package=package):
                plan = anchored_plan(source="negated.txt", quote="Treatment did not improve survival.")
                plan["slides"][0]["claim"] = "Treatment improves survival"
                report = module.validate_plan(plan, root=str(self.work))
                self.assertFalse(report["all_pass"], report)
                self.assertEqual(report["slides"][0]["claim_status"], "unsupported")
                self.assert_error_code(report, "negation_mismatch")
                self.assertEqual(report["semantic_entailment"], "unverified")

    def test_number_comma_syntax_and_malformed_source_tokens(self):
        (self.work / "numbers.txt").write_text(
            "Valid values 1,234 -1,234.50 +1.2e3 .5 and 1234.\n"
            "Malformed 1,2 12,34 1,234,56.\n", encoding="utf-8")
        for package, module in self.modules.items():
            with self.subTest(package=package, mode="legal-groups-sign-decimal-exponent"):
                plan = anchored_plan(
                    source="numbers.txt", quote="Valid values 1,234 -1,234.50 +1.2e3 .5 and 1234.",
                    numbers=[1234, "-1,234.50", "+1.2e3", ".5", "1,234"], include_ids=False)
                report = module.validate_plan(plan, root=str(self.work))
                self.assertTrue(report["all_pass"], report)
                matched = report["slides"][0]["sources"][0]["content_verification"]["checks"]["expected_numbers"]
                self.assertTrue(all(check["status"] == "pass" for check in matched))
            for invalid in ("1,2", "12,34", "1,234,56"):
                with self.subTest(package=package, mode="invalid-expected", value=invalid):
                    plan = anchored_plan(source="numbers.txt", quote="Malformed 1,2 12,34 1,234,56.",
                                         numbers=[invalid], include_ids=False)
                    report = module.validate_plan(plan, root=str(self.work))
                    self.assertFalse(report["all_pass"], report)
                    self.assert_error_code(report, "invalid_number_syntax")
                    self.assert_error_code(report, "required_evidence_unverified")
            for source_quote, unexpected in (("Malformed 1,2", 1), ("Malformed 1,2", 2),
                                             ("Malformed 12,34", 12), ("Malformed 12,34", 34),
                                             ("Malformed 1,234,56", 1234), ("Malformed 1,234,56", 56)):
                with self.subTest(package=package, mode="malformed-source", value=unexpected):
                    malformed_name = "malformed-%s.txt" % unexpected
                    (self.work / malformed_name).write_text(source_quote + ".\n", encoding="utf-8")
                    plan = anchored_plan(source=malformed_name, quote=source_quote + ".",
                                         numbers=[unexpected], include_ids=False)
                    report = module.validate_plan(plan, root=str(self.work))
                    self.assertFalse(report["all_pass"], report)
                    self.assert_error_code(report, "expected_numbers_missing")
                    check = report["slides"][0]["sources"][0]["content_verification"]["checks"]
                    self.assertEqual(check["expected_numbers"][0]["matched_tokens"], [])

    @unittest.skipUnless(PDFTOTEXT_AVAILABLE and MATPLOTLIB_AVAILABLE,
                         "real PDF test requires Matplotlib and environment pdftotext")
    def test_real_matplotlib_pdf_and_pdftotext_pass_and_failure_modes(self):
        pdf = self.work / "real.pdf"
        make_two_page_pdf(pdf)
        for package, module in self.modules.items():
            with self.subTest(package=package, mode="correct"):
                plan = anchored_plan(source="real.pdf", page=2)
                report = module.validate_plan(plan, root=str(self.work))
                self.assertTrue(report["all_pass"], report)
                self.assertTrue(report["source_content_verified"])
                content = report["slides"][0]["sources"][0]["content_verification"]
                self.assertEqual(content["page_count"], 2)
                self.assertEqual(content["checks"]["quote"]["actual_pages"], [2])
                self.assertEqual(report["slides"][0]["claim_status"], "textually_supported")
            failure_cases = (
                ("wrong-page", anchored_plan(source="real.pdf", page=1), "page_mismatch"),
                ("wrong-number", anchored_plan(source="real.pdf", page=2, numbers=[99]),
                 "expected_numbers_missing"),
                ("missing-quote", anchored_plan(source="real.pdf", page=2,
                                                quote="Quote absent from both pages."), "quote_not_found"),
            )
            for mode, plan, code in failure_cases:
                with self.subTest(package=package, mode=mode):
                    report = module.validate_plan(plan, root=str(self.work))
                    self.assertFalse(report["all_pass"], report)
                    self.assert_error_code(report, code)
                    self.assertNotEqual(report["slides"][0]["claim_status"], "textually_supported")

    def test_pdftotext_missing_is_unexecuted_unverified_and_required_blocks_pass(self):
        for package, module in self.modules.items():
            with self.subTest(package=package, mode="required"):
                plan = anchored_plan(source="paper.pdf")
                with mock.patch.object(module.os, "environ", {"PDFTOTEXT": ""}), \
                        mock.patch.object(module.shutil, "which", return_value=None):
                    report = module.validate_plan(plan, root=str(self.work))
                self.assertFalse(report["all_pass"], report)
                self.assertEqual(report["slides"][0]["claim_status"], "unverified")
                content = report["slides"][0]["sources"][0]["content_verification"]
                self.assertEqual(content["status"], "unexecuted")
                self.assertEqual(content["extraction_status"], "unexecuted")
                self.assertFalse(content["executed"])
                self.assert_error_code(report, "pdftotext_unavailable")
                self.assert_error_code(report, "required_evidence_unverified")
                self.assertFalse(report["source_content_verified"])
            with self.subTest(package=package, mode="optional-honest-partial"):
                plan = anchored_plan(source="paper.pdf")
                plan.pop("evidence_requirements")
                with mock.patch.object(module.os, "environ", {"PDFTOTEXT": ""}), \
                        mock.patch.object(module.shutil, "which", return_value=None):
                    report = module.validate_plan(plan, root=str(self.work))
                self.assertFalse(report["all_pass"], report)
                self.assertEqual(report["validation_status"], "partial")
                self.assertEqual(report["slides"][0]["claim_status"], "unverified")
                self.assertTrue(any(warning["code"] == "pdftotext_unavailable"
                                    for warning in report["warnings"]))

    def test_required_evidence_and_legacy_compatibility_gating(self):
        legacy = valid_plan()
        # A legacy quote field alone remains structure-only for old smoke fixtures.
        legacy["slides"][0]["sources"][0]["quote"] = "old unchecked quote"
        required = valid_plan()
        required["evidence_requirements"] = {"source_content": "required"}
        required["slides"] = [required["slides"][0]]
        required["meta"]["slide_count"] = 1
        for slide in required["slides"]:
            for source in slide["sources"]:
                source["source"] = "evidence.txt"
        for package, module in self.modules.items():
            with self.subTest(package=package, mode="legacy"):
                report = module.validate_plan(legacy, root=str(self.work))
                self.assertTrue(report["all_pass"], report)
                self.assertEqual(report["verification_mode"], "legacy_structure_only")
                self.assertEqual(report["slides"][0]["claim_status"], "unverified")
                self.assertFalse(report["source_content_verified"])
                self.assertTrue(any(w["code"] == "legacy_structure_only" for w in report["warnings"]))
            with self.subTest(package=package, mode="required-missing-anchors"):
                report = module.validate_plan(required, root=str(self.work))
                self.assertFalse(report["all_pass"], report)
                self.assert_error_code(report, "missing_content_anchor")
                self.assert_error_code(report, "required_evidence_unverified")
                self.assertTrue(all(slide["claim_status"] == "unverified" for slide in report["slides"]))
            with self.subTest(package=package, mode="required-empty-deck"):
                empty = {"evidence_requirements": {"source_content": "required"},
                         "meta": {"version": "empty", "slide_count": 0}, "slides": []}
                report = module.validate_plan(empty, root=str(self.work))
                self.assertFalse(report["all_pass"], report)
                self.assert_error_code(report, "required_evidence_unverified")

    def test_narrative_explicit_mapping_and_verified_evidence_pass(self):
        plan = narrative_plan(anchored=True)
        for package, module in self.modules.items():
            with self.subTest(package=package):
                report = module.validate_plan(plan, root=str(self.work))
                self.assertTrue(report["all_pass"], report)
                self.assertEqual(report["narrative_checks"]["status"], "pass")
                self.assertEqual(set(report["narrative_checks"]["coverage"]),
                                 {"problem", "method", "results", "limitations", "conclusion"})
                self.assertTrue(all(entry["evidence_status"] == "textually_supported"
                                    for entry in report["narrative_checks"]["coverage"].values()))

    def test_narrative_without_evidence_is_partial_and_duplicate_notes_fail(self):
        for package, module in self.modules.items():
            with self.subTest(package=package, mode="no-evidence"):
                report = module.validate_plan(narrative_plan(anchored=False), root=str(self.work))
                self.assertFalse(report["all_pass"], report)
                self.assertEqual(report["narrative_checks"]["status"], "partial")
                self.assert_error_code(report, "narrative_evidence_partial")
            with self.subTest(package=package, mode="duplicate-notes"):
                plan = narrative_plan(anchored=True)
                plan["slides"][1]["notes"] = plan["slides"][0]["notes"]
                report = module.validate_plan(plan, root=str(self.work))
                self.assertFalse(report["all_pass"], report)
                self.assertEqual(report["narrative_checks"]["status"], "fail")
                self.assert_error_code(report, "narrative_duplicate_notes")

    def test_narrative_does_not_infer_coverage_from_title_keywords(self):
        plan = narrative_plan(anchored=True)
        plan.pop("narrative_checks")
        plan["narrative_checks"] = {"paper_to_ppt": True}
        for slide, aspect in zip(plan["slides"], ("problem", "method", "results", "limitations", "conclusion")):
            slide["title"] = aspect
        for package, module in self.modules.items():
            with self.subTest(package=package):
                report = module.validate_plan(plan, root=str(self.work))
                self.assertFalse(report["all_pass"], report)
                self.assertEqual(report["narrative_checks"]["status"], "fail")
                self.assertEqual(sum(error["code"] == "narrative_coverage_missing"
                                     for error in report["errors"]), 5)

    def test_unsupported_content_source_is_reported_not_silently_passed(self):
        (self.work / "evidence.csv").write_text(self.source_text, encoding="utf-8")
        plan = anchored_plan(source="evidence.csv")
        for package, module in self.modules.items():
            with self.subTest(package=package):
                report = module.validate_plan(plan, root=str(self.work))
                self.assertFalse(report["all_pass"], report)
                self.assert_error_code(report, "source_unsupported")
                self.assertEqual(report["slides"][0]["claim_status"], "unsupported")
                self.assertFalse(report["source_content_verified"])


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
                                 "contact_sheet.png", "render.json", "pptx_sha256", "unexecuted",
                                 "evidence_quote", "claim_quote", "expected_numbers", "textually_supported",
                                 "partially_textually_supported", "anchors_verified_semantics_unverified",
                                 "semantic_entailment", "invalid_number_syntax", "negation_mismatch",
                                 "legacy_structure_only", "narrative_checks", "pdftotext", "22"):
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
