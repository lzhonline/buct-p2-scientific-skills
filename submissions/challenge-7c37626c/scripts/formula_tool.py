#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Formula parsing, symbol table and numeric/unit verification
(Skill resource for challenge-7c37626c).

Commands
  parse     --xml artifacts/source-formulas.xml --out formulas.json [--source NAME]
  symbols   --xml artifacts/publisher-source.xml --formulas formulas.json --out symbols.json [--defs defs.json]
  latex2expr --formula-id ID --formulas formulas.json [--out expr.txt]
  numeric   --expr "m*g*h" --vars vars.json [--claimed X] [--tol 1e-6] [--out out.json]
  --self-test

Honesty rules
  * parse never guesses missing formulas: an input with no MathML returns n_formulas=0 and a note
  * symbol definitions carry provenance: source_defined / agent_supplied / not_reported
  * numeric verification reports dimension mismatch and unsupported LaTeX instead of coercing
"""
from __future__ import annotations

import argparse
import ast
import json
import math
import os
import re
import sys
import xml.etree.ElementTree as ET

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import verify_contract as vk  # noqa: E402

GREEK = {
    "α": r"\alpha", "β": r"\beta", "γ": r"\gamma", "δ": r"\delta", "ε": r"\epsilon", "ϵ": r"\epsilon",
    "ζ": r"\zeta", "η": r"\eta", "θ": r"\theta", "ϑ": r"\vartheta", "ι": r"\iota", "κ": r"\kappa",
    "λ": r"\lambda", "μ": r"\mu", "ν": r"\nu", "ξ": r"\xi", "π": r"\pi", "ρ": r"\rho", "σ": r"\sigma",
    "τ": r"\tau", "υ": r"\upsilon", "φ": r"\phi", "ϕ": r"\phi", "χ": r"\chi", "ψ": r"\psi", "ω": r"\omega",
    "Γ": r"\Gamma", "Δ": r"\Delta", "∆": r"\Delta", "Θ": r"\Theta", "Λ": r"\Lambda", "Ξ": r"\Xi", "Π": r"\Pi",
    "Σ": r"\Sigma", "Φ": r"\Phi", "Ψ": r"\Psi", "Ω": r"\Omega",
}
OP_MAP = {
    "−": "-", "–": "-", "×": r"\times ", "·": r"\cdot ", "⋅": r"\cdot ", "≤": r"\le ", "≥": r"\ge ",
    "≠": r"\ne ", "≈": r"\approx ", "±": r"\pm ", "→": r"\to ", "∂": r"\partial ", "∞": r"\infty ",
    "∑": r"\sum ", "∏": r"\prod ", "∫": r"\int ", "∇": r"\nabla ", "∈": r"\in ", "∝": r"\propto ",
    "\u2062": r"\cdot ",  # INVISIBLE TIMES
    "\u2061": " ",       # FUNCTION APPLICATION
}
FUNCS = {"sin", "cos", "tan", "cot", "sec", "csc", "log", "ln", "exp", "lim", "max", "min", "det", "sup", "inf"}


def _local(tag):
    return tag.split("}")[-1]


_XML_KEEP = {"amp", "lt", "gt", "quot", "apos"}


def _read_xml(path):
    """Parse XML robustly: resolve HTML named entities (e.g. &Delta;) that are legal in
    JATS/HTML-ish XML but undefined in plain XML parsers."""
    with open(path, "rb") as handle:
        raw = handle.read()
    text = None
    for enc in ("utf-8-sig", "utf-8", "latin-1"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        text = raw.decode("utf-8", "replace")

    def repl(m):
        name = m.group(1)
        if name in _XML_KEEP:
            return m.group(0)
        try:
            from html.entities import html5
            ch = html5.get(name + ";")
            if ch:
                return ch
        except Exception:
            pass
        return m.group(0)

    text = re.sub(r"&([A-Za-z][A-Za-z0-9]+);", repl, text)
    return ET.fromstring(text.encode("utf-8"))


# ----------------------------------------------------------------------------- MathML -> LaTeX
class _Ctx:
    def __init__(self):
        self.symbols = []


def _mi_text(el):
    return "".join(el.itertext()).strip()


def _wrap(s, paren=False):
    return "(%s)" % s if paren else s


def _latex_delim(delimiter):
    """Return a delimiter accepted after \\left/\\right without losing MathML intent."""
    if delimiter == "":
        return "."
    return {"{": r"\{", "}": r"\}"}.get(delimiter, delimiter)


def _is_single_mi(el):
    return _local(el.tag) == "mi" and len(_mi_text(el)) == 1


def _conv_sequence(elements, ctx):
    """Convert adjacent nodes without merging single-letter identifiers.

    MathML uses adjacent <mi>x</mi><mi>y</mi> for x*y.  Delta-x is retained as
    the conventional compound \\Delta x rather than an explicit multiplication.
    """
    out = []
    previous = None
    for el in elements:
        if (previous is not None and _is_single_mi(previous) and _is_single_mi(el)
                and _mi_text(previous) not in ("Δ", "∆")):
            out.append(r"\cdot ")
        out.append(_conv(el, ctx))
        previous = el
    return "".join(out)


def _conv(el, ctx, is_root=False):
    """Convert a MathML element to LaTeX (best effort, structure preserving)."""
    tag = _local(el.tag)
    kids = list(el)
    if tag in ("math", "mstyle", "mpadded", "mrow", "mphantom", "merror"):
        return _conv_sequence(kids, ctx)
    if tag == "semantics":
        return _conv(kids[0], ctx) if kids else ""
    if tag in ("annotation", "annotation-xml"):
        return ""
    if tag == "mi":
        t = _mi_text(el)
        if len(t) == 1 and t in GREEK:
            ctx.symbols.append(t)
            return GREEK[t] + " "
        if t in ("log", "ln"):
            return "\\%s " % t
        if t in FUNCS:
            return r"\mathrm{%s}" % t
        if len(t) <= 6 and t.strip():
            ctx.symbols.append(t)
        if len(t) > 1 and re.search(r"[A-Za-z]", t) and not re.fullmatch(r"[a-zA-Z]+", t):
            return r"\mathrm{%s}" % t
        return t
    if tag == "mn":
        return _mi_text(el)
    if tag == "mo":
        t = _mi_text(el)
        t = OP_MAP.get(t, t)
        if t in ("+", "-", "=", "<", ">", ",", ";", ":", "!", "|", "/"):
            return " %s " % t if t not in (",", ";", ":", "!", "|") else t
        return t
    if tag == "mtext":
        return r"\text{%s}" % _mi_text(el)
    if tag == "mspace":
        return " "
    if tag == "mfrac":
        if len(kids) < 2:
            return ""
        return r"\frac{%s}{%s}" % (_conv(kids[0], ctx), _conv(kids[1], ctx))
    if tag == "msqrt":
        return r"\sqrt{%s}" % _conv_sequence(kids, ctx)
    if tag == "mroot":
        if len(kids) < 2:
            return ""
        return r"\sqrt[%s]{%s}" % (_conv(kids[1], ctx), _conv(kids[0], ctx))
    if tag == "msub":
        if len(kids) < 2:
            return ""
        base = _conv(kids[0], ctx); sub = _conv(kids[1], ctx)
        if re.fullmatch(r"[A-Za-z][A-Za-z0-9]*", base) and re.fullmatch(r"[A-Za-z0-9]+", sub):
            ctx.symbols.append("%s_%s" % (base, sub))
        return "{%s}_{%s}" % (base, sub)
    if tag == "msup":
        if len(kids) < 2:
            return ""
        return "{%s}^{%s}" % (_conv(kids[0], ctx), _conv(kids[1], ctx))
    if tag == "msubsup":
        if len(kids) < 3:
            return ""
        base = _conv(kids[0], ctx); sub = _conv(kids[1], ctx); sup = _conv(kids[2], ctx)
        if re.fullmatch(r"[A-Za-z][A-Za-z0-9]*", base) and re.fullmatch(r"[A-Za-z0-9]+", sub):
            ctx.symbols.append("%s_%s" % (base, sub))
        return "{%s}_{%s}^{%s}" % (base, sub, sup)
    if tag == "mover":
        if len(kids) < 2:
            return ""
        accent = _conv(kids[1], ctx)
        return r"\overset{%s}{%s}" % (accent, _conv(kids[0], ctx))
    if tag == "munder":
        if len(kids) < 2:
            return ""
        return r"\underset{%s}{%s}" % (_conv(kids[1], ctx), _conv(kids[0], ctx))
    if tag == "munderover":
        if len(kids) < 3:
            return ""
        return r"\underset{%s}{\overset{%s}{%s}}" % (_conv(kids[1], ctx), _conv(kids[2], ctx), _conv(kids[0], ctx))
    if tag == "mfenced":
        open_c = _latex_delim(el.get("open", "("))
        close_c = _latex_delim(el.get("close", ")"))
        separators = el.get("separators", ",").strip()
        converted = [_conv(k, ctx) for k in kids]
        inner = ""
        for i, item in enumerate(converted):
            if i:
                sep = separators[min(i - 1, len(separators) - 1)] if separators else ""
                inner += (sep + " ") if sep else " "
            inner += item
        return r"\left%s %s \right%s" % (open_c, inner, close_c)
    if tag == "mtable":
        rows = []
        ncols = 1
        for tr in kids:
            cells = [_conv(td, ctx) for td in list(tr)] if _local(tr.tag) in ("mtr", "mlabeledtr") else [_conv(tr, ctx)]
            ncols = max(ncols, len(cells))
            rows.append(" & ".join(cells))
        return r"\begin{array}{%s}%s\end{array}" % ("c" * ncols, r" \\ ".join(rows))
    if tag in ("mtr",):
        return " & ".join(_conv(k, ctx) for k in kids)
    # unknown: recurse
    return "".join(_conv(k, ctx) for k in kids)


def parse_mathml_file(xml_path, source_name=None):
    root = _read_xml(xml_path)
    formulas = []
    idx = 0
    # find every <math> element in document order; formula id from @id or nearest ancestor @id
    parent_map = {c: p for p in root.iter() for c in p}
    for el in root.iter():
        if _local(el.tag) != "math":
            continue
        idx += 1
        ctx = _Ctx()
        latex = _conv(el, ctx)
        latex = re.sub(r"\s+", " ", latex).strip()
        fid = el.get("id") or el.get("{http://www.w3.org/XML/1998/namespace}id")
        if not fid:
            p = parent_map.get(el)
            fid = p.get("id") if p is not None else None
        if not fid:
            fid = "math_%d" % idx
        wrapper = parent_map.get(el)
        eq_id = None
        if wrapper is not None and _local(wrapper.tag) in ("disp-formula", "inline-formula"):
            lab = [c for c in list(wrapper) if _local(c.tag) == "label"]
            eq_id = "".join(lab[0].itertext()).strip() if lab else wrapper.get("id")
        symbols = []
        for s in ctx.symbols:
            if s not in symbols and s not in FUNCS:
                symbols.append(s)
        formulas.append({"formula_id": fid, "label": eq_id, "latex": latex, "symbols": symbols,
                         "source": {"file": os.path.basename(xml_path), "locator": "math[%d]" % idx,
                                    "element_id": el.get("id") or fid}})
    return formulas


def cmd_parse(args):
    formulas = parse_mathml_file(args.xml, args.source)
    out = {"source_xml": args.xml, "n_formulas": len(formulas), "formulas": formulas}
    if not formulas:
        out["note"] = ("no MathML formula found in this file; report formula-level derivations/verification as "
                       "partial or insufficient_evidence rather than reconstructing formulas from memory")
    if args.out:
        vk.write_json(args.out, out)
    print(json.dumps({"n_formulas": len(formulas), "note": out.get("note"),
                      "sample": [{"formula_id": f["formula_id"], "latex": f["latex"][:160]} for f in formulas[:5]]},
                     ensure_ascii=False, indent=2))
    return 0


# ----------------------------------------------------------------------------- symbol table
def _atomic_paragraphs(xml_path):
    root = _read_xml(xml_path)
    paras = []
    for i, el in enumerate(root.iter()):
        if _local(el.tag) in ("p", "caption", "title"):
            text = re.sub(r"\s+", " ", "".join(el.itertext())).strip()
            if text:
                paras.append({"locator": el.get("id") or "%s[%d]" % (_local(el.tag), i), "text": text})
    return paras


def _sentences(text):
    # split on sentence enders while keeping abbreviations reasonably intact
    parts = re.split(r"(?<=[.!?。；;])\s+", text)
    return [p.strip() for p in parts if p.strip()]


def find_definitions(paras, symbols):
    """Return {symbol: [evidence,...]} where evidence has definition, quote, locator, provenance."""
    found = {}
    for sym in symbols:
        esc = re.escape(sym)
        pats = [
            re.compile(r"(?:where|here|in which|with)\s+%s\s+(?:is|denotes|represents|is defined as|stands for|is the)\s+([^.;。；]{3,200})" % esc, re.I),
            re.compile(r"\b%s\s+(?:is|denotes|represents)\s+(?:the\s+)?([^.;。；]{3,180})" % esc, re.I),
            re.compile(r"其中\s*%s\s*(?:为|是|表示|定义为)\s*([^。；]{2,140})" % esc),
            re.compile(r"式中\s*%s\s*(?:为|是|表示|定义为)\s*([^。；]{2,140})" % esc),
        ]
        for p in paras:
            for sent in _sentences(p["text"]):
                for pat in pats:
                    m = pat.search(sent)
                    if m:
                        found.setdefault(sym, []).append({
                            "definition": m.group(1).strip(" ,;:："),
                            "quote": sent[:400],
                            "locator": {"file": None, "paragraph_id": p["locator"]},
                            "provenance": "source_defined",
                        })
                        break
                if sym in found:
                    break
            if sym in found:
                break
    return found


def cmd_symbols(args):
    formulas = vk.read_json(args.formulas).get("formulas", [])
    symbols = []
    for f in formulas:
        for s in f.get("symbols", []):
            if s not in symbols:
                symbols.append(s)
    paras = _atomic_paragraphs(args.xml) if args.xml and os.path.exists(args.xml) else []
    found = find_definitions(paras, symbols)
    source_file = os.path.basename(args.xml) if args.xml else None
    agent_defs = {}
    if args.defs and os.path.exists(args.defs):
        agent_defs = vk.read_json(args.defs)
    table = []
    for s in symbols:
        evs = found.get(s, [])
        for e in evs:
            e["locator"]["file"] = source_file
        if evs:
            entry = {"symbol": s, "definition": evs[0]["definition"], "unit": None,
                     "provenance": "source_defined", "evidence": evs[:3]}
        elif s in agent_defs:
            ad = agent_defs[s] if isinstance(agent_defs[s], dict) else {"definition": str(agent_defs[s])}
            entry = {"symbol": s, "definition": ad.get("definition"), "unit": ad.get("unit"),
                     "provenance": "agent_supplied", "evidence": [{"quote": ad.get("quote"), "locator": ad.get("locator")}]}
        else:
            entry = {"symbol": s, "definition": None, "unit": None, "provenance": "not_reported", "evidence": []}
        table.append(entry)
    out = {"source_xml": source_file, "n_symbols": len(table), "symbols": table}
    if args.out:
        vk.write_json(args.out, out)
    print(json.dumps({"n_symbols": len(table), "defined": sum(1 for t in table if t["definition"]),
                      "not_reported": sum(1 for t in table if t["provenance"] == "not_reported"),
                      "sample": [{"symbol": t["symbol"], "definition": (t["definition"] or "")[:80], "provenance": t["provenance"]} for t in table[:8]]},
                     ensure_ascii=False, indent=2))
    return 0


# ----------------------------------------------------------------------------- LaTeX -> expression
def _read_group(s, i):
    """s[i] is '{'; return (content, index after matching '}')."""
    if i >= len(s) or s[i] != "{":
        # single token
        m = re.match(r"\\[A-Za-z]+|[A-Za-z0-9.]+", s[i:])
        if not m:
            return "", i + 1
        return m.group(0), i + len(m.group(0))
    depth = 0
    j = i
    while j < len(s):
        if s[j] == "{":
            depth += 1
        elif s[j] == "}":
            depth -= 1
            if depth == 0:
                return s[i + 1:j], j + 1
        j += 1
    return s[i + 1:], len(s)


def _replace_cmd_arg(s, name, fmt):
    """Replace commands with brace argument(s): \\name{a} or \\name{a}{b}."""
    out = []
    i = 0
    n = len(s)
    pat = re.compile(r"\\" + name + r"\b")
    while i < n:
        m = pat.search(s, i)
        if not m:
            out.append(s[i:]); break
        out.append(s[i:m.start()])
        j = m.end()
        while j < n and s[j] == " ":
            j += 1
        args = []
        for _ in range(fmt.count("{}")):
            arg, j2 = _read_group(s, j)
            args.append(arg)
            j = j2
            while j < n and s[j] == " ":
                j += 1
        # recurse into args
        args = [latex_to_expr(a, check=False) for a in args]
        out.append(fmt.format(*args))
        i = j
    return "".join(out)


def _replace_roots(s):
    """Replace both \\sqrt{x} and \\sqrt[n]{x}, including nested brace arguments."""
    out = []
    i = 0
    pat = re.compile(r"\\sqrt\b")
    while i < len(s):
        m = pat.search(s, i)
        if not m:
            out.append(s[i:])
            break
        out.append(s[i:m.start()])
        j = m.end()
        while j < len(s) and s[j] == " ":
            j += 1
        index = None
        if j < len(s) and s[j] == "[":
            end = s.find("]", j + 1)
            if end < 0:
                raise ValueError("unclosed root index in \\sqrt[n]{x}")
            index = s[j + 1:end]
            j = end + 1
            while j < len(s) and s[j] == " ":
                j += 1
        if j >= len(s):
            raise ValueError("missing radicand in \\sqrt")
        radicand, j = _read_group(s, j)
        radicand_expr = latex_to_expr(radicand, check=False)
        if index is None:
            out.append("sqrt(%s)" % radicand_expr)
        else:
            index_expr = latex_to_expr(index, check=False)
            out.append("((%s)**(1.0/(%s)))" % (radicand_expr, index_expr))
        i = j
    return "".join(out)


def latex_to_expr(latex, check=True):
    """Convert a simple algebra LaTeX string to a Python expression (no symbolic calculus)."""
    s = latex
    for a, b in ((r"\left", ""), (r"\right", ""), (r"\displaystyle", ""), (r"\,", " "), (r"\;", " "),
                 (r"\!", ""), (r"\quad", " "), (r"\qquad", " "), (r"\limits", "")):
        s = s.replace(a, b)
    # functions
    s = re.sub(r"\\(sin|cos|tan|cot|exp|log|ln)\b",
               lambda m: {"ln": "log", "log": "log10"}.get(m.group(1), m.group(1)), s)
    s = re.sub(r"\\log\b", "log10", s)
    s = re.sub(r"\\max\b", "max", s)
    s = re.sub(r"\\min\b", "min", s)
    s = re.sub(r"\\ln\b", "log", s)
    # greek
    for g, cmd in (("alpha", "alpha"), ("beta", "beta"), ("gamma", "gamma"), ("delta", "delta"), ("epsilon", "epsilon"),
                   ("zeta", "zeta"), ("eta", "eta"), ("theta", "theta"), ("kappa", "kappa"), ("lambda", "lambda"),
                   ("mu", "mu"), ("nu", "nu"), ("xi", "xi"), ("pi", "pi"), ("rho", "rho"), ("sigma", "sigma"),
                   ("tau", "tau"), ("phi", "phi"), ("chi", "chi"), ("psi", "psi"), ("omega", "omega"),
                   ("Gamma", "Gamma"), ("Delta", "Delta"), ("Theta", "Theta"), ("Lambda", "Lambda"), ("Pi", "Pi"),
                   ("Sigma", "Sigma"), ("Phi", "Phi"), ("Psi", "Psi"), ("Omega", "Omega")):
        s = re.sub(r"\\" + g + r"\b", cmd, s)
    s = re.sub(r"\\mathrm\{([^{}]*)\}", r"\1", s)
    s = re.sub(r"\\text\{([^{}]*)\}", r"\1", s)
    s = s.replace(r"\cdot", "*").replace(r"\times", "*")
    # \frac (nested safe: repeat)
    for _ in range(10):
        if r"\frac" not in s:
            break
        s2 = _replace_cmd_arg(s, "frac", "(({})/({}))")
        if s2 == s:
            break
        s = s2
    # \sqrt[n]{x} then \sqrt{x}; parse before generic function handling.
    s = _replace_roots(s)
    # MathML emits braced bases, including msubsup: {x}_{i}^{2}. Collapse
    # identifier subscripts before powers so the whole x_i becomes the base.
    ident = r"([A-Za-z][A-Za-z0-9]*)"
    for _ in range(10):
        before = s
        s = re.sub(r"\{\s*" + ident + r"\s*\}_\{\s*([A-Za-z0-9]+)\s*\}\^\{([^{}]*)\}",
                   r"((\1_\2)**(\3))", s)
        s = re.sub(ident + r"_\{\s*([A-Za-z0-9]+)\s*\}\^\{([^{}]*)\}",
                   r"((\1_\2)**(\3))", s)
        s = re.sub(r"\{\s*" + ident + r"\s*\}_\{\s*([A-Za-z0-9]+)\s*\}", r"\1_\2", s)
        s = re.sub(ident + r"_\{\s*([A-Za-z0-9]+)\s*\}", r"\1_\2", s)
        s = re.sub(r"\^\{\}", "", s)
        s = re.sub(r"\{([^{}]*)\}\^\{([^{}]*)\}", r"((\1)**(\2))", s)
        s = re.sub(r"([A-Za-z0-9_)])\^\{([^{}]*)\}", r"((\1)**(\2))", s)
        s = re.sub(r"([A-Za-z0-9_)])\^([A-Za-z0-9])", r"((\1)**(\2))", s)
        if s == before:
            break
    s = s.replace("{", "(").replace("}", ")")
    # implicit multiplication: number followed by name, ')' followed by name/number, name followed by '('
    s = re.sub(r"(?<=\d)\s*(?=[A-Za-z_])", "*", s)
    s = re.sub(r"\)\s*(?=[A-Za-z0-9_(])", ")*", s)
    s = re.sub(r"(?<=[A-Za-z_])\s+(?=[A-Za-z_])", "*", s)
    # name/)/digit followed by '(' means multiplication, unless the full name is a function.
    function_names = {"sqrt", "sin", "cos", "tan", "cot", "log", "log10", "exp", "abs", "min", "max"}

    def before_paren(m):
        token = m.group(1)
        return m.group(0) if token in function_names else token + " *("

    s = re.sub(r"([A-Za-z][A-Za-z0-9]*|[0-9_)])\s*\(", before_paren, s)
    s = re.sub(r"\s+", " ", s).strip()
    if check:
        bad = re.findall(r"\\[A-Za-z]+", s)
        if bad:
            raise ValueError("unsupported LaTeX construct(s): %s" % ", ".join(sorted(set(bad))))
    return s


def cmd_latex2expr(args):
    data = vk.read_json(args.formulas)
    target = None
    for f in data.get("formulas", []):
        if f.get("formula_id") == args.formula_id or f.get("label") == args.formula_id:
            target = f
            break
    if target is None:
        print(json.dumps({"error": "formula id not found: %s" % args.formula_id}), file=sys.stderr)
        return 1
    expr = latex_to_expr(target["latex"])
    out = {"formula_id": target["formula_id"], "latex": target["latex"], "expr": expr}
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(expr + "\n")
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


# ----------------------------------------------------------------------------- numeric + unit verification
SI_DIM = ("kg", "m", "s", "A", "K", "mol", "cd")
UNIT_DEF = {
    # name: (scale to SI, dims)
    "1": (1.0, (0, 0, 0, 0, 0, 0, 0)), "": (1.0, (0, 0, 0, 0, 0, 0, 0)),
    "kg": (1.0, (1, 0, 0, 0, 0, 0, 0)), "g": (1e-3, (1, 0, 0, 0, 0, 0, 0)),
    "m": (1.0, (0, 1, 0, 0, 0, 0, 0)), "km": (1e3, (0, 1, 0, 0, 0, 0, 0)), "cm": (1e-2, (0, 1, 0, 0, 0, 0, 0)),
    "mm": (1e-3, (0, 1, 0, 0, 0, 0, 0)), "um": (1e-6, (0, 1, 0, 0, 0, 0, 0)), "nm": (1e-9, (0, 1, 0, 0, 0, 0, 0)),
    "s": (1.0, (0, 0, 1, 0, 0, 0, 0)), "ms": (1e-3, (0, 0, 1, 0, 0, 0, 0)), "min": (60.0, (0, 0, 1, 0, 0, 0, 0)),
    "h": (3600.0, (0, 0, 1, 0, 0, 0, 0)), "Hz": (1.0, (0, 0, -1, 0, 0, 0, 0)),
    "A": (1.0, (0, 0, 0, 1, 0, 0, 0)), "K": (1.0, (0, 0, 0, 0, 1, 0, 0)), "mol": (1.0, (0, 0, 0, 0, 0, 1, 0)),
    "cd": (1.0, (0, 0, 0, 0, 0, 0, 1)),
    "N": (1.0, (1, 1, -2, 0, 0, 0, 0)), "J": (1.0, (1, 2, -2, 0, 0, 0, 0)), "Pa": (1.0, (1, -1, -2, 0, 0, 0, 0)),
    "W": (1.0, (1, 2, -3, 0, 0, 0, 0)), "C": (1.0, (0, 0, 1, 1, 0, 0, 0)), "V": (1.0, (1, 2, -3, -1, 0, 0, 0)),
    "ohm": (1.0, (1, 2, -3, -2, 0, 0, 0)), "L": (1e-3, (0, 3, 0, 0, 0, 0, 0)),
}


def parse_unit(unit_str):
    """Parse simple unit expressions like 'kg*m/s^2', 'N m', 'm s^-1' -> (scale, dims)."""
    if unit_str is None:
        return 1.0, (0, 0, 0, 0, 0, 0, 0)
    s = unit_str.strip().replace("·", "*").replace("⋅", "*").replace(" ", "*")
    if s in ("", "1", "dimensionless"):
        return 1.0, (0, 0, 0, 0, 0, 0, 0)
    scale = 1.0
    dims = [0.0] * 7
    token_re = re.compile(r"([*/]?)([A-Za-z]+|\d+)(?:\^(-?\d+(?:\.\d+)?))?")
    tokens = list(token_re.finditer(s))
    if not tokens:
        raise ValueError("cannot parse unit: %r" % unit_str)
    sign = 1
    pos = 0
    for token in tokens:
        if token.start() != pos:
            raise ValueError("cannot parse unit: %r" % unit_str)
        pos = token.end()
        op, name, exp = token.groups()
        if op == "/":
            sign = -1
        elif op == "*":
            sign = 1
        e = float(exp) if exp else 1.0
        e *= sign
        if name not in UNIT_DEF:
            raise ValueError("unknown unit: %s" % name)
        us, ud = UNIT_DEF[name]
        scale *= us ** e
        for i in range(7):
            dims[i] += ud[i] * e
    if pos != len(s):
        raise ValueError("cannot parse unit: %r" % unit_str)
    return scale, tuple(round(d, 6) for d in dims)


def format_dims(dims):
    parts = []
    for name, e in zip(SI_DIM, dims):
        if abs(e) > 1e-9:
            parts.append(name if abs(e - 1) < 1e-9 else "%s^%g" % (name, e))
    return "*".join(parts) if parts else "dimensionless"


def _sqrt_real(x):
    if x < 0:
        raise ValueError("sqrt requires a non-negative argument")
    return math.sqrt(x)


_ALLOWED_FUNCS = {"sqrt": (_sqrt_real, 0.5),
                  "log": (math.log, None), "log10": (math.log10, None), "exp": (math.exp, None),
                  "sin": (math.sin, None), "cos": (math.cos, None), "tan": (math.tan, None),
                  "abs": (abs, None), "min": (min, None), "max": (max, None)}
_CONSTS = {"pi": math.pi, "e": math.e}


def eval_with_units(expr, variables):
    """Evaluate arithmetic expr with variables {name: {'value':v,'unit':'...'}}.
    Return (raw_value, (scale_to_SI, dims)); SI value is raw_value * scale_to_SI."""
    tree = ast.parse(expr.strip(), mode="eval")

    def ev(node):
        if isinstance(node, ast.Expression):
            return ev(node.body)
        if isinstance(node, ast.Constant):
            if isinstance(node.value, (int, float)):
                return float(node.value), (1.0, (0.0,) * 7)
            raise ValueError("unsupported constant: %r" % (node.value,))
        if isinstance(node, ast.Name):
            if node.id in variables:
                v = variables[node.id]
                if isinstance(v, dict):
                    if "value" not in v or v["value"] is None:
                        raise ValueError("missing value for variable: %s" % node.id)
                    return float(v["value"]), parse_unit(v.get("unit"))
                return float(v), (1.0, (0.0,) * 7)
            if node.id in _CONSTS:
                return _CONSTS[node.id], (1.0, (0.0,) * 7)
            raise ValueError("unknown variable: %s" % node.id)
        if isinstance(node, ast.UnaryOp):
            v, u = ev(node.operand)
            if isinstance(node.op, ast.USub):
                return -v, u
            if isinstance(node.op, ast.UAdd):
                return v, u
            raise ValueError("unsupported unary operator")
        if isinstance(node, ast.BinOp):
            a, ua = ev(node.left); b, ub = ev(node.right)
            if isinstance(node.op, (ast.Add, ast.Sub)):
                if ua[1] != ub[1]:
                    raise ValueError("dimension mismatch in +/-: %s vs %s" % (format_dims(ua[1]), format_dims(ub[1])))
                scale_b = ub[0] / ua[0]
                return (a + scale_b * b if isinstance(node.op, ast.Add) else a - scale_b * b), ua
            if isinstance(node.op, ast.Mult):
                return a * b, (ua[0] * ub[0], tuple(x + y for x, y in zip(ua[1], ub[1])))
            if isinstance(node.op, ast.Div):
                if b == 0:
                    raise ValueError("division by zero")
                return a / b, (ua[0] / ub[0], tuple(x - y for x, y in zip(ua[1], ub[1])))
            if isinstance(node.op, ast.Pow):
                if ub[1] != (0.0,) * 7:
                    raise ValueError("exponent must be dimensionless")
                return a ** b, (ua[0] ** b, tuple(x * b for x in ua[1]))
            raise ValueError("unsupported binary operator")
        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name) or node.func.id not in _ALLOWED_FUNCS:
                raise ValueError("unsupported function")
            fname = node.func.id
            f, d = _ALLOWED_FUNCS[fname]
            args = [ev(a) for a in node.args]
            if fname in ("min", "max"):
                if not args:
                    raise ValueError("%s requires at least one argument" % fname)
                dims = args[0][1][1]
                if any(u[1] != dims for _, u in args[1:]):
                    raise ValueError("dimension mismatch in %s" % fname)
                return f(args, key=lambda item: item[0] * item[1][0])
            if len(args) == 1:
                v, u = args[0]
                if d is not None:  # sqrt
                    return f(v), (u[0] ** d, tuple(x * d for x in u[1]))
                if u[1] != (0.0,) * 7:
                    raise ValueError("function %s requires a dimensionless argument (got %s)" % (fname, format_dims(u[1])))
                return f(v), (1.0, (0.0,) * 7)
            raise ValueError("unsupported call arity")
        raise ValueError("unsupported syntax node: %s" % type(node).__name__)

    return ev(tree)


def cmd_numeric(args):
    variables = vk.read_json(args.vars) if args.vars else {}
    expr = args.expr
    if os.path.exists(expr):
        expr = open(expr, "r", encoding="utf-8").read().strip()
    # equation form "LHS = RHS" -> evaluate RHS (documented convenience)
    if "=" in expr and expr.count("=") == 1:
        expr = expr.split("=", 1)[1].strip()
    value, u = eval_with_units(expr, variables)
    value_si = value * u[0]
    out = {"expr": expr, "value_SI": value_si, "unit_scale_to_SI": u[0], "dims": list(u[1]),
           "unit_string_SI": format_dims(u[1])}
    if args.claimed is not None:
        signed = value_si - args.claimed
        absolute = abs(signed)
        rel = absolute / abs(args.claimed) if args.claimed != 0 else None
        out.update({"claimed": args.claimed, "signed_diff": signed, "abs_diff": absolute, "rel_diff": rel,
                    "match": bool((rel is not None and rel <= args.tol) or absolute <= args.tol),
                    "tol": args.tol})
    if args.out:
        vk.write_json(args.out, out)
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


# ----------------------------------------------------------------------------- self-test
def _self_test():
    tmp = vk.selftest_dir("formula_selftest_")
    mathml = """<?xml version="1.0" encoding="UTF-8"?>
<article xmlns:m="http://www.w3.org/1998/Math/MathML">
  <disp-formula id="eq1"><label>(1)</label>
    <m:math id="f1">
      <m:mi>E</m:mi><m:mo>=</m:mo><m:mi>m</m:mi><m:msup><m:mi>c</m:mi><m:mn>2</m:mn></m:msup>
    </m:math>
  </disp-formula>
  <disp-formula id="eq2"><label>(2)</label>
    <m:math id="f2">
      <m:mi>v</m:mi><m:mo>=</m:mo><m:mfrac><m:mrow><m:mi>&#x0394;</m:mi><m:mi>x</m:mi></m:mrow><m:mrow><m:mi>&#x0394;</m:mi><m:mi>t</m:mi></m:mrow></m:mfrac>
      <m:mo>+</m:mo><m:msqrt><m:mfrac><m:mn>1</m:mn><m:mn>2</m:mn></m:mfrac></m:msqrt>
    </m:math>
  </disp-formula>
  <disp-formula id="eq3"><label>(3)</label>
    <m:math id="f3">
      <m:mi>y</m:mi><m:mo>=</m:mo><m:msubsup><m:mi>x</m:mi><m:mi>i</m:mi><m:mn>2</m:mn></m:msubsup>
      <m:mo>+</m:mo><m:mroot><m:mn>8</m:mn><m:mn>3</m:mn></m:mroot>
      <m:mo>+</m:mo><m:mi>log</m:mi><m:mfenced><m:mn>100</m:mn></m:mfenced>
    </m:math>
  </disp-formula>
</article>"""
    xml_path = os.path.join(tmp, "source-formulas.xml")
    with open(xml_path, "w", encoding="utf-8") as f:
        f.write(mathml)
    formulas = parse_mathml_file(xml_path)
    assert len(formulas) == 3, formulas
    assert "E" in formulas[0]["latex"] and "m" in formulas[0]["latex"] and "^{2}" in formulas[0]["latex"], formulas[0]
    assert r"\frac" in formulas[1]["latex"] and r"\sqrt" in formulas[1]["latex"], formulas[1]
    assert "_{i}^{2}" in formulas[2]["latex"] and r"\sqrt[3]{8}" in formulas[2]["latex"], formulas[2]
    assert "x_i" in formulas[2]["symbols"], formulas[2]
    # latex -> expr
    e1 = latex_to_expr(formulas[0]["latex"])
    assert "**" in e1 and "= " in e1, e1
    assert "*(" in e1, e1  # implicit multiplication m((c)**2) must become m*((c)**2)
    e2 = latex_to_expr(formulas[1]["latex"])
    assert "(((" in e2 or "/" in e2, e2
    e3 = latex_to_expr(formulas[2]["latex"])
    assert "x_i" in e3 and "1.0/(3)" in e3 and "log10" in e3 and "log10 *(" not in e3, e3
    v3, u3 = eval_with_units(e3.split("=", 1)[1], {"x_i": 3.0})
    assert abs(v3 * u3[0] - 13.0) < 1e-12, (e3, v3, u3)
    # numeric evaluation with units (if expr is an equation, cmd_numeric uses the RHS)
    vars_ = {"m": {"value": 1.0, "unit": "kg"}, "c": {"value": 3e8, "unit": "m/s"}}
    rhs = e1.split("=", 1)[1].strip() if "=" in e1 else e1
    v, u = eval_with_units(rhs, vars_)
    assert abs(v - 9e16) < 1e-3 and format_dims(u[1]) == "kg*m^2*s^-2", (rhs, v, u)
    # Prefixed units must be converted before reporting/comparing value_SI.
    scaled_vars = os.path.join(tmp, "scaled-vars.json")
    vk.write_json(scaled_vars, {"x": {"value": 1, "unit": "cm"}, "y": {"value": 1, "unit": "m"}})
    scaled_out = os.path.join(tmp, "scaled-numeric.json")
    rc = cmd_numeric(argparse.Namespace(expr="x+y", vars=scaled_vars, claimed=1.01, tol=1e-12, out=scaled_out))
    scaled = vk.read_json(scaled_out)
    assert rc == 0 and abs(scaled["value_SI"] - 1.01) < 1e-12 and scaled["match"], scaled
    vmax, umax = eval_with_units("max(x,y)", vk.read_json(scaled_vars))
    assert abs(vmax * umax[0] - 1.0) < 1e-12, (vmax, umax)
    # dimension mismatch must fail
    try:
        eval_with_units("m + s", {"m": {"value": 1, "unit": "kg"}, "s": {"value": 1, "unit": "m"}})
        raise AssertionError("dimension mismatch not detected")
    except ValueError as e:
        assert "dimension mismatch" in str(e)
    # JATS paragraphs -> symbol definitions
    jats = """<?xml version="1.0" encoding="UTF-8"?>
<article><body><sec><p id="p1">The energy is given by Eq. (1), where m is the rest mass of the particle in kilograms and c is the speed of light.</p>
    <p id="p2">Here v denotes the average velocity.</p></sec></body></article>"""
    jp = os.path.join(tmp, "publisher-source.xml")
    with open(jp, "w", encoding="utf-8") as f:
        f.write(jats)
    formula_json = os.path.join(tmp, "formulas.json"); vk.write_json(formula_json, {"formulas": formulas})
    sym_out = os.path.join(tmp, "symbols.json")
    rc = cmd_symbols(argparse.Namespace(xml=jp, formulas=formula_json, defs=None, out=sym_out))
    assert rc == 0
    syms = {s["symbol"]: s for s in vk.read_json(sym_out)["symbols"]}
    assert syms["m"]["provenance"] == "source_defined" and "rest mass" in syms["m"]["definition"], syms.get("m")
    assert syms.get("t", {}).get("provenance") == "not_reported", syms.get("t")
    # Default MathML namespace plus a two-column piecewise matrix.
    cases_xml = os.path.join(tmp, "cases.xml")
    with open(cases_xml, "w", encoding="utf-8") as f:
        f.write("""<article xmlns="http://www.w3.org/1998/Math/MathML"><math id="cases">
        <mfenced open="{" close=""><mtable>
        <mtr><mtd><mi>x</mi></mtd><mtd><mtext>positive</mtext></mtd></mtr>
        <mtr><mtd><mo>-</mo><mi>x</mi></mtd><mtd><mtext>otherwise</mtext></mtd></mtr>
        </mtable></mfenced></math></article>""")
    cases = parse_mathml_file(cases_xml)
    assert len(cases) == 1 and r"\left\{" in cases[0]["latex"] and r"\right." in cases[0]["latex"], cases
    assert r"\begin{array}{cc}" in cases[0]["latex"] and " & " in cases[0]["latex"], cases
    # empty / missing formula branch
    empty_xml = os.path.join(tmp, "empty.xml")
    with open(empty_xml, "w", encoding="utf-8") as f:
        f.write("<article><p>Summary metrics only; no formula representation in this snapshot.</p></article>")
    f0 = parse_mathml_file(empty_xml)
    assert f0 == [], f0
    print("SELF-TEST PASSED")
    print("  tmp:", tmp)
    print("  formulas:", [(f["formula_id"], f["latex"]) for f in formulas])
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="Formula parsing / symbol table / numeric-unit verification toolkit")
    sub = ap.add_subparsers(dest="cmd")
    p = sub.add_parser("parse"); p.add_argument("--xml", required=True); p.add_argument("--out", required=True); p.add_argument("--source", default=None); p.set_defaults(func=cmd_parse)
    p = sub.add_parser("symbols"); p.add_argument("--xml", required=True); p.add_argument("--formulas", required=True); p.add_argument("--out", required=True); p.add_argument("--defs", default=None); p.set_defaults(func=cmd_symbols)
    p = sub.add_parser("latex2expr"); p.add_argument("--formula-id", required=True); p.add_argument("--formulas", required=True); p.add_argument("--out", default=None); p.set_defaults(func=cmd_latex2expr)
    p = sub.add_parser("numeric")
    p.add_argument("--expr", required=True, help="Python-style arithmetic expression, or a path to a file containing it")
    p.add_argument("--vars", default=None, help="JSON: {name: {'value': v, 'unit': 'kg*m/s^2'}}")
    p.add_argument("--claimed", type=float, default=None); p.add_argument("--tol", type=float, default=1e-6)
    p.add_argument("--out", default=None)
    p.set_defaults(func=cmd_numeric)
    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args(argv)
    if args.self_test:
        return _self_test()
    if not getattr(args, "cmd", None):
        ap.print_help(); return 2
    try:
        return args.func(args)
    except Exception as e:
        print(json.dumps({"error": str(e)}, ensure_ascii=False), file=sys.stderr)
        return 4


if __name__ == "__main__":
    sys.exit(main())
