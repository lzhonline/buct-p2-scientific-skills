#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Synthetic contract/finalizer regression tests. No official case data."""
import hashlib
import json
import os
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PKG = os.path.join(ROOT, "submissions", "agent-6aefb2fd")
sys.path.insert(0, os.path.join(PKG, "scripts"))
import verify_contract as vk  # noqa: E402


class ContractFinalizerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = vk.selftest_dir("audit_contract_")
        self.case = os.path.join(self.tmp, "case.json")
        self.out = os.path.join(self.tmp, "out")
        os.makedirs(self.out, exist_ok=True)
        vk.write_json(self.case, {
            "case_id": "synthetic-contract-001",
            "output_contract": {"fields": {
                "summary": {"type": "string"},
                "n_rows": {"type": "integer"},
                "optional_notes": {"type": "array"},
            }},
        })
        self.script = os.path.join(PKG, "scripts", "finalize_result.py")

    def run_cli(self, *extra):
        return subprocess.run([sys.executable, "-B", self.script,
                               "--case", self.case, "--out", self.out] + list(extra),
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              text=True, encoding="utf-8", errors="replace")

    def test_init_preserves_all_fields_as_null_then_bundle_replaces(self):
        proc = self.run_cli("--init")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        result = vk.read_json(os.path.join(self.out, "result.json"))
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["case_id"], "synthetic-contract-001")
        for field in ("summary", "n_rows", "optional_notes"):
            self.assertIn(field, result)
            self.assertIsNone(result[field])
        self.assertEqual(len(result["contract_coverage"]["fields_unmapped"]), 3)

        artefact = os.path.join(self.out, "report.txt")
        with open(artefact, "w", encoding="utf-8") as f:
            f.write("synthetic report\n")
        bundle = os.path.join(self.tmp, "bundle.json")
        vk.write_json(bundle, {
            "status": "success", "results": {"n_rows": 2},
            "sources": [{"file": "case.json", "locator": "synthetic"}],
            "uncertainty": [], "change_records": [], "artifacts": ["report.txt"],
            "overrides": {"summary": "two synthetic rows", "optional_notes": []},
        })
        proc = self.run_cli("--bundle", bundle)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        result = vk.read_json(os.path.join(self.out, "result.json"))
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["summary"], "two synthetic rows")
        self.assertEqual(result["n_rows"], 2)
        self.assertEqual(result["contract_coverage"]["fields_unmapped"], [])

    def test_success_with_unmapped_fields_is_rejected(self):
        proc = self.run_cli("--init")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        path = os.path.join(self.out, "result.json")
        result = vk.read_json(path)
        result["status"] = "success"
        vk.write_json(path, result)
        proc = self.run_cli("--check-only")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("status=success", proc.stdout)

    def test_missing_bundle_is_rejected(self):
        proc = self.run_cli()
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("--bundle", proc.stderr)

    def test_shared_helpers_are_identical_across_packages(self):
        for name in ("verify_contract.py", "finalize_result.py"):
            digests = []
            for pkg in sorted(os.listdir(os.path.join(ROOT, "submissions"))):
                path = os.path.join(ROOT, "submissions", pkg, "scripts", name)
                with open(path, "rb") as f:
                    digests.append(hashlib.sha256(f.read()).hexdigest())
            self.assertEqual(len(digests), 10, "expected one helper copy per official BUCT package")
            self.assertEqual(len(set(digests)), 1, name)


if __name__ == "__main__":
    unittest.main()
