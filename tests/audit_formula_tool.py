#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Offline regression audit for challenge-7c37626c/scripts/formula_tool.py.

All XML and numerical inputs are synthetic regression fixtures, not official cases.
Run: python tests/audit_formula_tool.py
"""
import contextlib
import importlib.util
import io
import json
import os
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "submissions", "challenge-7c37626c", "scripts", "formula_tool.py")
SPEC = importlib.util.spec_from_file_location("audited_formula_tool", SCRIPT)
ft = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(ft)


class FormulaToolAudit(unittest.TestCase):
    def parse_text(self, text):
        with tempfile.TemporaryDirectory(prefix="formula_audit_") as tmp:
            path = os.path.join(tmp, "input.xml")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(text)
            return ft.parse_mathml_file(path)

    def test_default_namespace_piecewise_and_matrix_columns(self):
        formulas = self.parse_text("""<article xmlns="http://www.w3.org/1998/Math/MathML">
          <math id="piece"><mfenced open="{" close=""><mtable>
            <mtr><mtd><mi>x</mi></mtd><mtd><mtext>positive</mtext></mtd></mtr>
            <mtr><mtd><mo>-</mo><mi>x</mi></mtd><mtd><mtext>otherwise</mtext></mtd></mtr>
          </mtable></mfenced></math></article>""")
        self.assertEqual(len(formulas), 1)
        latex = formulas[0]["latex"]
        self.assertIn(r"\left\{", latex)
        self.assertIn(r"\right.", latex)
        self.assertIn(r"\begin{array}{cc}", latex)
        self.assertIn(" & ", latex)
        self.assertEqual(formulas[0]["source"]["element_id"], "piece")

    def test_msubsup_nth_root_and_logarithms_are_computable(self):
        expr = ft.latex_to_expr(r"y = {x}_{i}^{2} + \sqrt[3]{\frac{8}{1}} + \log(100) + \ln(e)")
        rhs = expr.split("=", 1)[1]
        value, unit = ft.eval_with_units(rhs, {"x_i": 3.0})
        self.assertAlmostEqual(value * unit[0], 14.0)
        self.assertIn("x_i", expr)
        self.assertNotIn("log10 *(", expr)
        greek = ft.latex_to_expr(r"{\alpha}_{max}^{2}")
        value, unit = ft.eval_with_units(greek, {"alpha_max": 4.0})
        self.assertEqual(value * unit[0], 16.0)

    def test_numeric_outputs_and_claimed_comparison_use_si(self):
        variables = {
            "x": {"value": 1, "unit": "cm"},
            "y": {"value": 1, "unit": "m"},
            "z": {"value": 4, "unit": "cm^2"},
        }
        cases = (("x+y", 1.01, "m"), ("x*y", 0.01, "m^2"), ("sqrt(z)", 0.02, "m"))
        with tempfile.TemporaryDirectory(prefix="formula_audit_") as tmp:
            vars_path = os.path.join(tmp, "vars.json")
            with open(vars_path, "w", encoding="utf-8") as handle:
                json.dump(variables, handle)
            for expr, expected, dims in cases:
                with self.subTest(expr=expr):
                    out_path = os.path.join(tmp, "out.json")
                    args = ft.argparse.Namespace(expr=expr, vars=vars_path, claimed=None, tol=1e-12, out=out_path)
                    with contextlib.redirect_stdout(io.StringIO()):
                        self.assertEqual(ft.cmd_numeric(args), 0)
                    with open(out_path, encoding="utf-8") as handle:
                        result = json.load(handle)
                    self.assertAlmostEqual(result["value_SI"], expected)
                    self.assertEqual(result["unit_string_SI"], dims)
            out_path = os.path.join(tmp, "claimed.json")
            args = ft.argparse.Namespace(expr="x+y", vars=vars_path, claimed=1.01, tol=1e-12, out=out_path)
            with contextlib.redirect_stdout(io.StringIO()):
                ft.cmd_numeric(args)
            with open(out_path, encoding="utf-8") as handle:
                result = json.load(handle)
            self.assertTrue(result["match"])
            self.assertAlmostEqual(result["abs_diff"], 0.0)
            # A computed value below the claim still has a non-negative absolute difference.
            args = ft.argparse.Namespace(expr="x+y", vars=vars_path, claimed=2.0, tol=1e-12, out=out_path)
            with contextlib.redirect_stdout(io.StringIO()):
                ft.cmd_numeric(args)
            with open(out_path, encoding="utf-8") as handle:
                result = json.load(handle)
            self.assertAlmostEqual(result["signed_diff"], -0.99)
            self.assertAlmostEqual(result["abs_diff"], 0.99)
            self.assertFalse(result["match"])

    def test_adjacent_identifiers_and_invisible_times(self):
        formulas = self.parse_text("""<article><math id="product"><mi>x</mi><mi>y</mi>
          <mo>&#x2062;</mo><mi>z</mi></math></article>""")
        self.assertEqual(len(formulas), 1)
        self.assertIn(r"\cdot", formulas[0]["latex"])
        expr = ft.latex_to_expr(formulas[0]["latex"])
        value, unit = ft.eval_with_units(expr, {"x": 2.0, "y": 3.0, "z": 4.0})
        self.assertEqual(value * unit[0], 24.0)

    def test_min_max_and_invalid_numeric_inputs_fail_honestly(self):
        variables = {"x": {"value": 90, "unit": "cm"}, "y": {"value": 1, "unit": "m"}}
        value, unit = ft.eval_with_units("max(x,y)", variables)
        self.assertAlmostEqual(value * unit[0], 1.0)
        with self.assertRaisesRegex(ValueError, "dimension mismatch"):
            ft.eval_with_units("min(x,t)", {"x": {"value": 1, "unit": "m"}, "t": {"value": 1, "unit": "s"}})
        with self.assertRaisesRegex(ValueError, "missing value"):
            ft.eval_with_units("x+1", {"x": {"unit": "m"}})
        with self.assertRaisesRegex(ValueError, "cannot parse unit"):
            ft.parse_unit("m$$s")
        with self.assertRaisesRegex(ValueError, "non-negative"):
            ft.eval_with_units("sqrt(x)", {"x": -1})

    def test_source_definition_provenance_and_empty_formula_branch(self):
        paras = [
            {"locator": "p-en", "text": "where m is the rest mass of the particle."},
            {"locator": "p-zh", "text": "其中 T 为绝对温度。"},
        ]
        found = ft.find_definitions(paras, ["m", "T", "unknown"])
        self.assertEqual(found["m"][0]["provenance"], "source_defined")
        self.assertEqual(found["m"][0]["locator"]["paragraph_id"], "p-en")
        self.assertIn("rest mass", found["m"][0]["definition"])
        self.assertIn("绝对温度", found["T"][0]["definition"])
        self.assertNotIn("unknown", found)
        self.assertEqual(self.parse_text("<article><p>No formula representation.</p></article>"), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
