#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Validate slide-plan structure and verify textual source-content anchors.

This tool checks whether declared quotes, numbers, pages, and figure/table labels
occur in the cited source text. Anchor checks yield only ``anchors_verified``.
A claim is ``textually_supported`` only when its normalized text is contained in
a same-page evidence quote (or explicit ``claim_quote``). Even that status does
NOT establish semantic entailment, scientific truth, causal interpretation, or
visual correctness; ``semantic_entailment`` is always explicitly ``unverified``.

TXT/MD/JSON files are read directly. PDFs are extracted with the environment's
``pdftotext`` and split at form-feed page boundaries. An unavailable extractor is
reported as ``unexecuted``/``unverified``, never as a content pass.

Existing plans may use ``evidence`` instead of ``sources`` and ``slide_id``
instead of ``id``. Structure-only legacy fixtures remain accepted with a warning.
Formal paper-to-PPT work should declare ``evidence_requirements.source_content``
as ``required`` and provide content anchors for every claim.

CLI:
  python evidence_map.py validate --plan plan.json --out evidence_map.json [--root /input]
  python evidence_map.py --self-test
"""
from __future__ import annotations

import argparse
import copy
from decimal import Decimal, InvalidOperation
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from unittest import mock

LOCATOR_PATTERNS = {
    "page": re.compile(r"(?:\b(?:p|pp|page|pages)\s*\.?\s*\d+|第\s*\d+\s*页)", re.I),
    "figure": re.compile(r"(?:\b(?:fig|figure)\s*\.?\s*[a-z]?\d+[a-z]?|图\s*(?:[a-z]?\d+|[一二三四五六七八九十]+))", re.I),
    "table": re.compile(r"(?:\b(?:table|tab)\s*\.?\s*[a-z]?\d+[a-z]?|表\s*(?:[a-z]?\d+|[一二三四五六七八九十]+))", re.I),
    "section": re.compile(
        r"(?:\b(?:section|sec|chapter|chap|introduction|methods?|results?|discussion|appendix|supplement(?:ary)?)\b|"
        r"第\s*\d+\s*[章节]|章节|引言|方法|结果|讨论|附录|补充材料)", re.I),
    "data_file": re.compile(
        r"(?:^|[\\/])[^\\/]+\.(?:csv|tsv|txt|json|xlsx|xls|sqlite|db|npz|npy|parquet)(?:$|[#:])|"
        r"^[^\\/]+\.(?:csv|tsv|txt|json|xlsx|xls|sqlite|db|npz|npy|parquet)$", re.I),
}
CHECK_NAMES = (
    "stable_ids", "claims", "sources", "locators", "source_files",
    "figures", "notes", "version", "slide_count", "source_content",
    "required_evidence", "narrative",
)
DIRECT_EXTENSIONS = {".txt", ".md", ".markdown", ".json"}
MODERN_ANCHOR_KEYS = {
    "page", "evidence_quote", "verbatim_quote", "claim_quote", "expected_numbers",
    "figure", "figure_id", "figure_label", "table", "table_id", "table_label",
}
QUOTE_KEYS = ("evidence_quote", "verbatim_quote", "quote")
NARRATIVE_ASPECTS = ("problem", "method", "results", "limitations", "conclusion")
NARRATIVE_ALIASES = {
    "question": "problem", "research_question": "problem", "gap": "problem",
    "methods": "method", "methodology": "method", "result": "results",
    "limitation": "limitations", "boundary": "limitations", "boundaries": "limitations",
    "conclusions": "conclusion", "summary": "conclusion",
}
# Commas are accepted only as complete thousands groups. Source candidates use
# comma-aware boundaries so malformed 1,2 / 12,34 / 1,234,56 cannot be split
# into smaller valid tokens (for example, 12 or 2).
NUMBER_BODY = r"(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:\.[0-9]+)?|\.[0-9]+"
NUMBER_TOKEN = r"[-+]?(?:" + NUMBER_BODY + r")(?:[eE][-+]?[0-9]+)?"
EXPECTED_NUMBER_RE = re.compile(r"^" + NUMBER_TOKEN + r"$")
NUMBER_CANDIDATE_RE = re.compile(
    r"(?<![A-Za-z0-9_.,])[-+]?(?:[0-9]+(?:,[0-9]*)*|\.[0-9]+)"
    r"(?:\.[0-9]+)?(?:[eE][-+]?[0-9]+)?(?![A-Za-z0-9_.,])"
)
PAGE_RE = re.compile(r"(?:\b(?:p|pp|page|pages)\s*\.?\s*(\d+)|第\s*(\d+)\s*页)", re.I)


def _norm(value):
    return " ".join(str(value or "").split()).strip()


def _source_entries(slide):
    """Accept sources and the slidetool-compatible evidence alias."""
    raw = slide.get("sources") if "sources" in slide else slide.get("evidence")
    if raw is None:
        return None
    return raw if isinstance(raw, list) else raw


def _locator_kinds(locator):
    return [kind for kind, pattern in LOCATOR_PATTERNS.items() if pattern.search(locator)]


def _resolve(root, value):
    if not value or re.match(r"^[a-z][a-z0-9+.-]*://", value, re.I):
        return None
    return value if os.path.isabs(value) else os.path.join(root, value)


def _bullet_text(bullet):
    return _norm(bullet.get("text")) if isinstance(bullet, dict) else _norm(bullet)


def _body_candidates(slide):
    title = _norm(slide.get("title"))
    subtitle = _norm(slide.get("subtitle"))
    bullets = [_bullet_text(item) for item in slide.get("bullets") or []]
    figure = slide.get("figure")
    caption = _norm(figure.get("caption")) if isinstance(figure, dict) else ""
    body = _norm(" ".join([subtitle] + bullets + [caption]))
    full = _norm(" ".join([title, subtitle] + bullets + [caption]))
    bullet_only = _norm(" ".join(bullets))
    return {value for value in (body, full, bullet_only) if value}


def _new_checks():
    return {name: {"pass": True, "errors": []} for name in CHECK_NAMES}


def _as_bool(value):
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return bool(value)
    if isinstance(value, str):
        if value.strip().lower() in ("required", "true", "yes", "1", "on"):
            return True
        if value.strip().lower() in ("optional", "false", "no", "0", "off", "none"):
            return False
    return False


def _required_evidence(plan):
    """Recognize explicit task/plan requirements without guessing from prose."""
    if not isinstance(plan, dict):
        return False
    containers = [plan]
    for key in ("task", "meta", "requirements"):
        if isinstance(plan.get(key), dict):
            containers.append(plan[key])
    for container in containers:
        for key in ("required_evidence", "evidence_required", "require_source_content",
                    "source_content_required"):
            value = container.get(key)
            if isinstance(value, (list, tuple, set)):
                if value:
                    return True
            elif _as_bool(value):
                return True
    for key in ("evidence_requirements", "content_verification"):
        value = plan.get(key)
        if _as_bool(value):
            return True
        if isinstance(value, dict):
            for field in ("source_content", "content", "required", "required_evidence"):
                if _as_bool(value.get(field)):
                    return True
    return False


def _claim_info(slide):
    raw = slide.get("claim")
    if isinstance(raw, dict):
        text = _norm(raw.get("text") or raw.get("statement") or raw.get("claim"))
        return text, raw
    return _norm(raw), {}


def _has_modern_anchors(value):
    return isinstance(value, dict) and any(key in value for key in MODERN_ANCHOR_KEYS)


def _plan_has_modern_anchors(plan):
    if not isinstance(plan, dict) or not isinstance(plan.get("slides"), list):
        return False
    for slide in plan["slides"]:
        if not isinstance(slide, dict):
            continue
        _text, claim = _claim_info(slide)
        if _has_modern_anchors(claim):
            return True
        raw = _source_entries(slide)
        if isinstance(raw, list) and any(_has_modern_anchors(item) for item in raw):
            return True
    return False


def _anchor(item, claim, keys, default=None):
    for container in (item, claim):
        if not isinstance(container, dict):
            continue
        for key in keys:
            if key in container:
                return container[key]
    return default


def _declared_page(item, claim):
    raw = _anchor(item, claim, ("page", "pdf_page", "page_number"))
    locator = _norm(_anchor(item, claim, ("locator",), ""))
    locator_match = PAGE_RE.search(locator)
    locator_page = None
    if locator_match:
        locator_page = int(locator_match.group(1) or locator_match.group(2))
    if raw in (None, ""):
        return locator_page, locator_page, None
    try:
        if isinstance(raw, bool):
            raise ValueError
        page = int(raw)
        if page < 1 or str(raw).strip() not in (str(page), "%d.0" % page):
            raise ValueError
    except (TypeError, ValueError):
        return None, locator_page, "page must be a positive integer: %r" % (raw,)
    if locator_page is not None and locator_page != page:
        return page, locator_page, "page field %d disagrees with locator page %d" % (page, locator_page)
    return page, locator_page, None


def _quote_request(item, claim):
    values = []
    for container in (item, claim):
        if not isinstance(container, dict):
            continue
        for key in QUOTE_KEYS:
            if key in container:
                values.append((key, container[key]))
    if not values:
        return None, None
    nonempty = [(key, value) for key, value in values if value not in (None, "")]
    if not nonempty:
        return "", "evidence quote is empty"
    first = _norm(nonempty[0][1])
    if not first:
        return "", "evidence quote must contain non-whitespace text"
    if any(_norm(value) != first for _key, value in nonempty[1:]):
        return first, "quote/evidence_quote/verbatim_quote aliases disagree"
    return first, None


def _claim_quote_request(item, claim):
    marker = object()
    raw = _anchor(item, claim, ("claim_quote",), marker)
    if raw is marker:
        return None, None
    if raw in (None, "") or not _norm(raw):
        return "", "claim_quote must contain non-whitespace text"
    return _norm(raw), None


def _numbers_request(item, claim):
    marker = object()
    raw = _anchor(item, claim, ("expected_numbers",), marker)
    if raw is marker:
        return None, []
    if isinstance(raw, (str, int, float)) and not isinstance(raw, bool):
        raw = [raw]
    if not isinstance(raw, list) or not raw:
        return [], ["expected_numbers must be a non-empty array (a scalar is accepted)"]
    values = []
    errors = []
    for value in raw:
        text = "" if value is None else str(value).strip()
        if (isinstance(value, bool) or value is None or
                not EXPECTED_NUMBER_RE.fullmatch(text)):
            errors.append("invalid number syntax (use no commas or legal thousands groups): %r" % (value,))
            continue
        try:
            number = Decimal(text.replace(",", ""))
            if not number.is_finite():
                raise InvalidOperation
            values.append({"raw": value, "decimal": number})
        except (InvalidOperation, ValueError):
            errors.append("invalid number syntax (use no commas or legal thousands groups): %r" % (value,))
    return values, errors


def _identifier_request(item, claim, kind):
    keys = (kind, kind + "_id", kind + "_label")
    raw = _anchor(item, claim, keys)
    if isinstance(raw, dict):
        raw = raw.get("label") or raw.get("id") or raw.get("number")
    if raw not in (None, ""):
        if isinstance(raw, bool):
            return "", "%s identifier is invalid" % kind
        text = _norm(raw)
        if re.fullmatch(r"[A-Za-z]?\d+[A-Za-z]?", text, re.I):
            prefix = "Fig." if kind == "figure" else "Table"
            text = "%s %s" % (prefix, text)
        return text, None
    locator = _norm(item.get("locator")) if isinstance(item, dict) else ""
    match = LOCATOR_PATTERNS[kind].search(locator)
    return (_norm(match.group(0)), None) if match else (None, None)


def _identifier_regex(identifier, kind):
    text = _norm(identifier)
    match = re.search(r"([A-Za-z]?\d+[A-Za-z]?|[一二三四五六七八九十]+)\s*$", text)
    if not match:
        return None
    number = re.escape(match.group(1))
    if re.search(r"[\u4e00-\u9fff]", text):
        label = r"(?:图|表)" if kind == "figure" else r"(?:表|图)"
        # If the identifier explicitly starts with 图/表, do not broaden its kind.
        if text.startswith("图"):
            label = "图"
        elif text.startswith("表"):
            label = "表"
    else:
        label = r"(?:fig|figure)" if kind == "figure" else r"(?:table|tab)"
    return re.compile(r"(?<![A-Za-z0-9])" + label + r"\s*\.?\s*" + number + r"(?![A-Za-z0-9])", re.I)


def _matching_pages(pages, predicate):
    return [number for number in sorted(pages) if predicate(pages[number])]


def _numeric_tokens(text):
    result = []
    for match in NUMBER_CANDIDATE_RE.finditer(text):
        token = match.group(0)
        if not EXPECTED_NUMBER_RE.fullmatch(token):
            continue
        try:
            value = Decimal(token.replace(",", ""))
            if value.is_finite():
                result.append((token, value))
        except InvalidOperation:
            pass
    return result


def _negation_mismatch(claim_text, quote_text):
    """Conservative polarity guard for explicit improve/did-not-improve conflicts.

    This is a contradiction guard, not a semantic-entailment model. It requires
    the same improvement predicate family and opposite explicit polarity.
    """
    claim = _norm(claim_text).casefold()
    quote = _norm(quote_text).casefold()
    if not claim or not quote:
        return None
    predicate = r"(?:improve|improves|improved|improving|improvement)"
    claim_positive = bool(re.search(r"\b" + predicate + r"\b", claim)) and not bool(re.search(
        r"\b(?:not|no|never|without)\b[^.!?;]{0,40}\b" + predicate + r"\b|"
        r"\b(?:failed|fails)\s+to\s+improve\b", claim))
    quote_negative = bool(re.search(
        r"\b(?:did|does|do)\s+not\s+improve\b|"
        r"\bnot\s+(?:improve|improves|improved|improving)\b|"
        r"\b(?:no|never|without)\s+improvement\b|"
        r"\b(?:failed|fails)\s+to\s+improve\b", quote))
    quote_has_predicate = bool(re.search(r"\b" + predicate + r"\b", quote))
    if claim_positive and quote_negative and quote_has_predicate:
        return {
            "predicate": "improve", "claim_polarity": "positive",
            "evidence_polarity": "negative",
        }
    return None


def _number_pages(pages, expected):
    return _matching_pages(pages, lambda text: any(value == expected for _token, value in _numeric_tokens(text)))


def _read_direct_pages(path):
    with open(path, "r", encoding="utf-8-sig", errors="strict") as handle:
        text = handle.read()
    return _split_pages(text)


def _split_pages(text):
    raw_pages = text.split("\f")
    while raw_pages and not raw_pages[-1].strip():
        raw_pages.pop()
    return {index: value for index, value in enumerate(raw_pages, 1)}


def _extract_pdf_pages(path):
    """Return all PDF pages using pdftotext's form-feed page delimiters."""
    executable = os.environ.get("PDFTOTEXT") or shutil.which("pdftotext")
    if not executable:
        return {"status": "unexecuted", "reason": "pdftotext_unavailable", "pages": {}}
    try:
        proc = subprocess.run(
            [executable, "-layout", path, "-"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, encoding="utf-8", errors="replace", timeout=45, check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return {"status": "unexecuted", "reason": "pdftotext_execution_failed",
                "message": str(exc), "pages": {}}
    if proc.returncode != 0:
        return {"status": "unexecuted", "reason": "pdftotext_failed",
                "message": _norm(proc.stderr) or "exit code %d" % proc.returncode, "pages": {}}
    return {"status": "pass", "pages": _split_pages(proc.stdout),
            "command": [executable, "-layout", path, "-"]}


def _source_pages(resolved, pdf_cache):
    extension = os.path.splitext(resolved)[1].lower()
    if extension in DIRECT_EXTENSIONS:
        try:
            return {"status": "pass", "pages": _read_direct_pages(resolved), "source_type": extension[1:]}
        except (OSError, UnicodeError) as exc:
            return {"status": "fail", "reason": "source_read_failed", "message": str(exc),
                    "pages": {}, "source_type": extension[1:]}
    if extension == ".pdf":
        key = os.path.abspath(resolved)
        if key not in pdf_cache:
            pdf_cache[key] = _extract_pdf_pages(key)
        result = dict(pdf_cache[key])
        result["source_type"] = "pdf"
        return result
    return {"status": "fail", "reason": "source_unsupported",
            "message": "content verification supports TXT/MD/JSON and PDF, not %s" % (extension or "no extension"),
            "pages": {}, "source_type": extension[1:] or "unknown"}


def _verify_source_content(item, claim, resolved, root, required, modern_plan, pdf_cache,
                           claim_text=None):
    """Verify anchors and conservative same-page textual support for one source."""
    quote, quote_error = _quote_request(item, claim)
    claim_quote, claim_quote_error = _claim_quote_request(item, claim)
    claim_text = _norm(claim_text)
    numbers, number_errors = _numbers_request(item, claim)
    figure, figure_error = _identifier_request(item, claim, "figure")
    table, table_error = _identifier_request(item, claim, "table")
    page, locator_page, page_error = _declared_page(item, claim)
    item_modern = _has_modern_anchors(item) or _has_modern_anchors(claim)
    requested = required or item_modern
    output = {
        "status": "not_requested", "executed": False, "page": page,
        "locator_page": locator_page, "evidence_quote": quote, "claim_quote": claim_quote,
        "expected_numbers": [entry["raw"] for entry in numbers] if numbers else ([] if numbers == [] else None),
        "figure": figure, "table": table, "assertion_count": 0,
        "anchors_verified": False, "claim_text_support": "unverified",
        "semantic_entailment": "unverified", "checks": {}, "errors": [],
    }
    if not requested:
        output["status"] = "legacy_structure_only"
        return output

    def issue(code, message, **details):
        entry = {"code": code, "message": message}
        entry.update(details)
        output["errors"].append(entry)

    for error in (page_error, quote_error, claim_quote_error, figure_error, table_error):
        if error:
            issue("invalid_content_anchor", error)
    for error in number_errors:
        issue("invalid_number_syntax", error)

    assertions = (int(bool(quote)) + int(bool(claim_quote)) + len(numbers or []) +
                  int(bool(figure)) + int(bool(table)))
    output["assertion_count"] = assertions
    if not root or not resolved:
        output["status"] = "unexecuted"
        issue("root_not_supplied" if not root else "source_not_local",
              "content verification needs --root and a local source file")
        return output
    if not os.path.isfile(resolved):
        output["status"] = "unexecuted"
        issue("source_unavailable", "source file is unavailable; content was not read")
        return output

    loaded = _source_pages(resolved, pdf_cache)
    output["source_type"] = loaded.get("source_type")
    if loaded["status"] == "unexecuted":
        output["status"] = "unexecuted"
        output["extraction_status"] = "unexecuted"
        issue(loaded.get("reason", "source_extraction_unexecuted"),
              loaded.get("message") or "source extraction was not executed")
        return output
    if loaded["status"] != "pass":
        output["status"] = "fail"
        issue(loaded.get("reason", "source_read_failed"), loaded.get("message", "source could not be read"))
        return output

    output["executed"] = True
    output["extraction_status"] = "pass"
    pages = loaded["pages"]
    output["page_count"] = len(pages)
    page_valid = page is None or page in pages
    output["checks"]["page"] = {
        "status": "pass" if page_valid else "fail",
        "declared_page": page, "available_pages": sorted(pages),
    }
    if not page_valid:
        issue("page_mismatch", "declared page %d does not exist in extracted source" % page,
              declared_page=page, available_pages=sorted(pages))
    selected = pages.get(page, "") if page is not None else "\n".join(pages[number] for number in sorted(pages))
    normalized_selected = _norm(selected)

    if quote:
        found = bool(quote and quote in normalized_selected)
        actual_pages = [] if found else _matching_pages(pages, lambda text: quote in _norm(text))
        check = {"status": "pass" if found else "fail", "actual_pages": actual_pages}
        if found:
            check["actual_pages"] = [page] if page is not None else actual_pages or _matching_pages(
                pages, lambda text: quote in _norm(text))
        output["checks"]["quote"] = check
        if not found:
            if actual_pages and page is not None:
                issue("page_mismatch", "quote occurs on page(s) %s, not declared page %d" %
                      (", ".join(map(str, actual_pages)), page),
                      field="evidence_quote", declared_page=page, actual_pages=actual_pages)
            else:
                issue("quote_not_found", "normalized verbatim quote is absent from the cited source text",
                      declared_page=page, actual_pages=actual_pages)

    if claim_quote:
        found = claim_quote in normalized_selected
        actual_pages = [] if found else _matching_pages(pages, lambda text: claim_quote in _norm(text))
        check = {"status": "pass" if found else "fail", "actual_pages": actual_pages}
        if found:
            check["actual_pages"] = [page] if page is not None else actual_pages or _matching_pages(
                pages, lambda text: claim_quote in _norm(text))
        output["checks"]["claim_quote"] = check
        if not found:
            if actual_pages and page is not None:
                issue("page_mismatch", "claim_quote occurs on page(s) %s, not declared page %d" %
                      (", ".join(map(str, actual_pages)), page),
                      field="claim_quote", declared_page=page, actual_pages=actual_pages)
            else:
                issue("claim_quote_not_found", "normalized claim_quote is absent from the cited source text",
                      declared_page=page, actual_pages=actual_pages)

    number_checks = []
    selected_tokens = _numeric_tokens(selected)
    for entry in numbers or []:
        expected = entry["decimal"]
        matches = [token for token, value in selected_tokens if value == expected]
        actual_pages = [] if matches else _number_pages(pages, expected)
        check = {"expected": entry["raw"], "status": "pass" if matches else "fail",
                 "matched_tokens": matches, "actual_pages": actual_pages}
        number_checks.append(check)
        if not matches:
            if actual_pages and page is not None:
                issue("page_mismatch", "expected number %s occurs on page(s) %s, not declared page %d" %
                      (entry["raw"], ", ".join(map(str, actual_pages)), page),
                      field="expected_numbers", expected=entry["raw"], declared_page=page, actual_pages=actual_pages)
            else:
                issue("expected_numbers_missing", "expected numeric token is absent: %s" % entry["raw"],
                      expected=entry["raw"], declared_page=page, actual_pages=actual_pages,
                      kind="numbers_missing")
    if numbers:
        output["checks"]["expected_numbers"] = number_checks

    for kind, identifier in (("figure", figure), ("table", table)):
        if not identifier:
            continue
        pattern = _identifier_regex(identifier, kind)
        if pattern is None:
            issue("invalid_content_anchor", "%s identifier has no numeric/Chinese label: %s" % (kind, identifier))
            continue
        found = bool(pattern.search(selected))
        actual_pages = [] if found else _matching_pages(pages, lambda text: bool(pattern.search(text)))
        output["checks"][kind] = {"status": "pass" if found else "fail",
                                  "identifier": identifier, "actual_pages": actual_pages}
        if not found:
            if actual_pages and page is not None:
                issue("page_mismatch", "%s occurs on page(s) %s, not declared page %d" %
                      (identifier, ", ".join(map(str, actual_pages)), page),
                      field=kind, declared_page=page, actual_pages=actual_pages)
            else:
                issue(kind + "_not_found", "%s identifier is absent from cited source text: %s" % (kind, identifier),
                      declared_page=page, actual_pages=actual_pages)

    if assertions == 0:
        issue("missing_content_anchor",
              "page/locator alone does not verify support; add evidence_quote, expected_numbers, figure, or table")

    # Textual support is deliberately narrower than anchor verification. The
    # complete normalized claim must occur inside a quote found on one cited
    # page. An explicit claim_quote takes precedence over evidence_quote.
    support_quote = claim_quote if claim_quote is not None else quote
    support_field = "claim_quote" if claim_quote is not None else "evidence_quote"
    support_pages = []
    if claim_text and support_quote:
        for candidate_page in sorted(pages):
            if page is not None and candidate_page != page:
                continue
            if support_quote in _norm(pages[candidate_page]) and claim_text in support_quote:
                support_pages.append(candidate_page)
    claim_check = {
        "status": "pass" if support_pages else "unverified",
        "claim": claim_text, "quote_field": support_field if support_quote else None,
        "actual_pages": support_pages, "semantic_entailment": "unverified",
    }
    if support_quote:
        mismatch = _negation_mismatch(claim_text, support_quote)
        if mismatch:
            claim_check["status"] = "fail"
            claim_check["negation_mismatch"] = mismatch
            output["claim_text_support"] = "negation_mismatch"
            issue("negation_mismatch",
                  "claim and same-page quote have opposite explicit improvement polarity",
                  claim=claim_text, quote_field=support_field, **mismatch)
        elif support_pages:
            output["claim_text_support"] = "textually_supported"
        else:
            output["claim_text_support"] = "anchors_verified_semantics_unverified"
    output["checks"]["claim_text"] = claim_check
    if output["errors"]:
        output["status"] = "fail"
    else:
        output["status"] = "anchors_verified"
        output["anchors_verified"] = True
    return output


def _claim_status(content_records):
    active = [record for record in content_records if record["status"] != "legacy_structure_only"]
    if not active:
        return "unverified"
    statuses = [record["status"] for record in active]
    textual = [record for record in active if
               record["status"] == "anchors_verified" and
               record.get("claim_text_support") == "textually_supported"]
    if any(error.get("code") == "negation_mismatch"
           for record in active for error in record.get("errors", [])):
        return "unsupported"
    if len(textual) == len(active):
        return "textually_supported"
    if "fail" in statuses:
        if textual:
            return "partially_textually_supported"
        if all(record["status"] == "fail" and record.get("assertion_count") == 0 and
               all(error["code"] in ("missing_content_anchor", "invalid_content_anchor",
                                     "invalid_number_syntax")
                   for error in record.get("errors", []))
               for record in active):
            return "unverified"
        return "unsupported"
    if textual:
        return "partially_textually_supported"
    if all(status == "anchors_verified" for status in statuses):
        return "anchors_verified_semantics_unverified"
    return "unverified"


def _narrative_config(plan):
    if not isinstance(plan, dict):
        return None
    raw = plan.get("narrative_checks")
    if raw in (None, False):
        return None
    if raw is True:
        return {"enabled": True, "paper_to_ppt": True}
    if isinstance(raw, dict):
        if raw.get("enabled") is False:
            return None
        return raw
    return {"enabled": True, "paper_to_ppt": True, "invalid": True}


def _validate_narrative(config, mapped_slides, fail, warn):
    result = {"status": "pass", "paper_to_ppt": True,
              "required_aspects": list(NARRATIVE_ASPECTS), "coverage": {},
              "duplicate_notes": [], "mapping_source": "explicit_page_map_or_slide_roles"}
    if not config:
        return result
    by_id = {slide["id"]: slide for slide in mapped_slides if slide.get("id")}
    raw_map = config.get("page_map", config.get("coverage", config.get("mapping")))
    mapping = {aspect: [] for aspect in NARRATIVE_ASPECTS}
    if isinstance(raw_map, dict):
        for raw_aspect, raw_ids in raw_map.items():
            aspect = NARRATIVE_ALIASES.get(str(raw_aspect).strip().lower(), str(raw_aspect).strip().lower())
            if aspect not in mapping:
                fail("narrative", "unknown narrative aspect: %s" % raw_aspect, code="narrative_mapping_invalid")
                continue
            ids = [raw_ids] if isinstance(raw_ids, str) else raw_ids
            if not isinstance(ids, list):
                fail("narrative", "narrative page map for %s must be a slide id or array" % raw_aspect,
                     code="narrative_mapping_invalid")
                continue
            mapping[aspect].extend(_norm(value) for value in ids if _norm(value))
    else:
        for slide in mapped_slides:
            roles = slide.get("narrative_roles") or []
            for role in roles:
                if role in mapping and slide.get("id"):
                    mapping[role].append(slide["id"])

    for aspect in NARRATIVE_ASPECTS:
        ids = list(dict.fromkeys(mapping[aspect]))
        missing_ids = [slide_id for slide_id in ids if slide_id not in by_id]
        for slide_id in missing_ids:
            fail("narrative", "narrative %s maps to unknown slide id: %s" % (aspect, slide_id),
                 slide_id=slide_id, code="narrative_mapping_invalid")
        ids = [slide_id for slide_id in ids if slide_id in by_id]
        if not ids:
            fail("narrative", "paper-to-PPT narrative lacks explicit page mapping for %s" % aspect,
                 code="narrative_coverage_missing")
            result["coverage"][aspect] = {"slide_ids": [], "status": "missing", "evidence_status": "unverified"}
            continue
        statuses = [by_id[slide_id]["claim_status"] for slide_id in ids]
        if all(status == "textually_supported" for status in statuses):
            evidence_status = "textually_supported"
        elif any(status == "unsupported" for status in statuses):
            evidence_status = "unsupported"
        elif any(status in ("partially_textually_supported", "textually_supported") for status in statuses):
            evidence_status = "partially_textually_supported"
        elif all(status == "anchors_verified_semantics_unverified" for status in statuses):
            evidence_status = "anchors_verified_semantics_unverified"
        else:
            evidence_status = "unverified"
        result["coverage"][aspect] = {"slide_ids": ids, "status": "mapped", "evidence_status": evidence_status}

    seen_notes = {}
    for slide in mapped_slides:
        notes = _norm(slide.get("notes"))
        if not notes:
            continue
        if notes in seen_notes:
            duplicate = {"first_slide_id": seen_notes[notes], "slide_id": slide.get("id")}
            result["duplicate_notes"].append(duplicate)
            fail("narrative", "speaker notes are duplicated across slides %s and %s" %
                 (seen_notes[notes], slide.get("id")), slide_id=slide.get("id"),
                 code="narrative_duplicate_notes")
        else:
            seen_notes[notes] = slide.get("id")

    evidence_states = [entry["evidence_status"] for entry in result["coverage"].values()]
    if result["duplicate_notes"] or any(entry["status"] == "missing" for entry in result["coverage"].values()):
        result["status"] = "fail"
    elif any(state != "textually_supported" for state in evidence_states):
        result["status"] = "partial"
        fail("narrative", "narrative coverage is mapped but at least one aspect lacks same-page textual support",
             code="narrative_evidence_partial")
        warn("narrative_evidence_partial",
             "Narrative result is partial; explicit page mapping is not scientific narrative proof.")
    else:
        result["status"] = "pass"
    result["scope_note"] = (
        "Explicit page mapping plus source-text support only; titles/keywords are not used as proof of scientific narrative quality."
    )
    return result


def validate_plan(plan, root=None, plan_path=None):
    """Return an evidence map; never infer that referenced science is true."""
    checks = _new_checks()
    mapped_slides = []
    warnings = []
    pdf_cache = {}
    required = _required_evidence(plan)
    modern_plan = required or _plan_has_modern_anchors(plan)

    def fail(check, message, slide_id=None, index=None, code=None, **details):
        entry = {"code": code or check, "message": message}
        if slide_id is not None:
            entry["slide_id"] = slide_id
        if index is not None:
            entry["slide"] = index
        entry.update(details)
        checks[check]["pass"] = False
        checks[check]["errors"].append(entry)

    def warn(code, message, slide_id=None, **details):
        entry = {"code": code, "message": message}
        if slide_id is not None:
            entry["slide_id"] = slide_id
        entry.update(details)
        warnings.append(entry)

    if not isinstance(plan, dict):
        fail("sources", "plan must be a JSON object")
        slides = []
        meta = {}
    else:
        slides = plan.get("slides")
        meta = plan.get("meta") or {}
        if not isinstance(slides, list):
            fail("slide_count", "plan.slides must be an array")
            slides = []
        if not isinstance(meta, dict):
            fail("version", "plan.meta must be an object")
            meta = {}

    if slides and not modern_plan:
        warn("legacy_structure_only",
             "No modern content anchor was declared; only structure/path checks ran. Formal paper-to-PPT plans must require source content.")

    seen_ids = {}
    for index, slide in enumerate(slides, 1):
        if not isinstance(slide, dict):
            for check in ("stable_ids", "claims", "sources"):
                fail(check, "slide entry must be an object", index=index)
            continue
        slide_id = _norm(slide.get("id") or slide.get("slide_id"))
        claim, claim_anchor = _claim_info(slide)
        notes = _norm(slide.get("notes"))
        if not slide_id:
            fail("stable_ids", "missing non-empty id (slide_id is accepted as an alias)", index=index)
        elif slide_id in seen_ids:
            fail("stable_ids", "duplicate slide id; first used on slide %d" % seen_ids[slide_id], slide_id, index)
        else:
            seen_ids[slide_id] = index
        if not claim:
            fail("claims", "missing page-level claim", slide_id or None, index)

        if ("sources" in slide and "evidence" in slide and
                slide.get("sources") != slide.get("evidence")):
            fail("sources", "sources and evidence aliases differ; keep them identical for slidetool compatibility",
                 slide_id or None, index)
        raw_sources = _source_entries(slide)
        sources_out = []
        seen_locators = {}
        if not isinstance(raw_sources, list):
            fail("sources", "sources must be an array (evidence is accepted as an alias)", slide_id or None, index)
            raw_sources = []
        elif not raw_sources:
            fail("sources", "sources array must not be empty", slide_id or None, index)
        for source_index, item in enumerate(raw_sources, 1):
            if not isinstance(item, dict):
                fail("sources", "source %d must be an object with source and locator" % source_index,
                     slide_id or None, index)
                continue
            source_name = _norm(item.get("source") or item.get("file") or item.get("path"))
            locator = _norm(item.get("locator"))
            kinds = _locator_kinds(locator)
            record = {
                "source": source_name, "locator": locator, "locator_kinds": kinds,
                "quote": item.get("quote"), "evidence_quote": item.get("evidence_quote"),
                "exists": None, "resolved_path": None,
            }
            if not source_name:
                fail("sources", "source %d has no source/file/path" % source_index, slide_id or None, index)
            if not locator:
                fail("locators", "source %d has an empty locator" % source_index, slide_id or None, index)
            elif not kinds:
                fail("locators", "locator must identify a page, figure, table, section, or data file: %s" % locator,
                     slide_id or None, index)
            duplicate_key = (source_name.casefold(), locator.casefold())
            if locator and duplicate_key in seen_locators:
                fail("locators", "duplicate source+locator on this slide; first occurrence is source %d" %
                     seen_locators[duplicate_key], slide_id or None, index)
            elif locator:
                seen_locators[duplicate_key] = source_index
            resolved = None
            if root and source_name:
                resolved = _resolve(os.path.abspath(root), source_name)
                if resolved is not None:
                    resolved = os.path.abspath(resolved)
                    record["resolved_path"] = resolved
                    record["exists"] = os.path.isfile(resolved)
                    if not record["exists"]:
                        fail("source_files", "referenced source file does not exist: %s" % source_name,
                             slide_id or None, index)
            content = _verify_source_content(item, claim_anchor, resolved, root, required, modern_plan, pdf_cache,
                                             claim_text=claim)
            record["content_verification"] = content
            record["source_content_verified"] = content["status"] == "anchors_verified"
            record["anchors_verified"] = content["anchors_verified"]
            for content_error in content["errors"]:
                code = content_error["code"]
                unexecuted_codes = {
                    "root_not_supplied", "source_not_local", "source_unavailable",
                    "pdftotext_unavailable", "pdftotext_execution_failed", "pdftotext_failed",
                }
                message = "source %d: %s" % (source_index, content_error["message"])
                details = {key: value for key, value in content_error.items() if key not in ("code", "message")}
                if code in unexecuted_codes and not required:
                    warn(code, message + "; content remains unverified", slide_id or None,
                         source=source_name, **details)
                else:
                    fail("source_content", message, slide_id or None, index, code=code,
                         source=source_name, **details)
            sources_out.append(record)

        figure = slide.get("figure")
        figure_out = None
        figure_present = ("figure" in slide and figure is not None and
                          figure is not False and figure != "")
        if figure_present:
            if isinstance(figure, str):
                figure = {"path": figure}
            if not isinstance(figure, dict):
                fail("figures", "figure must be a path string or an object", slide_id or None, index)
                figure = {}
            figure_path = _norm(figure.get("path"))
            origin = _norm(figure.get("origin") or figure.get("kind") or "paper_figure").lower()
            caption = _norm(figure.get("caption"))
            figure_out = {
                "path": figure_path, "origin": origin, "caption": caption,
                "exists": None, "resolved_path": None,
            }
            if not figure_path:
                fail("figures", "figure path is missing", slide_id or None, index)
            elif root:
                resolved = _resolve(os.path.abspath(root), figure_path)
                if resolved is not None:
                    figure_out["resolved_path"] = os.path.abspath(resolved)
                    figure_out["exists"] = os.path.isfile(resolved)
                    if not figure_out["exists"]:
                        fail("figures", "figure file does not exist: %s" % figure_path, slide_id or None, index)
            source_kinds = {kind for source in sources_out for kind in source["locator_kinds"]}
            schematic = origin in ("schematic", "diagram", "illustration", "示意图", "概念图")
            data_figure = origin in ("chart", "data_figure", "replotted", "数据图", "重绘图")
            if schematic:
                if not re.search(r"示意|概念|原理|schematic|concept|illustration", caption, re.I):
                    fail("figures", "schematic caption must explicitly distinguish it from experimental results",
                         slide_id or None, index)
            elif data_figure:
                if not ({"data_file", "figure"} & source_kinds):
                    fail("figures", "data/replotted figure needs a data-file or original-figure locator",
                         slide_id or None, index)
            elif "figure" not in source_kinds:
                fail("figures", "paper/experimental figure needs an original figure-number source locator",
                     slide_id or None, index)

        if notes and notes in _body_candidates(slide):
            fail("notes", "speaker notes exactly repeat the slide body (whitespace-normalized comparison)",
                 slide_id or None, index)
        claim_status = _claim_status([source["content_verification"] for source in sources_out])
        if required and claim_status != "textually_supported":
            fail("required_evidence",
                 "required evidence needs same-page textual support; claim status is %s" % claim_status,
                 slide_id or None, index, code="required_evidence_unverified", claim_status=claim_status)
        roles = slide.get("narrative_roles", slide.get("narrative_role", []))
        roles = [roles] if isinstance(roles, str) else roles
        normalized_roles = []
        if isinstance(roles, list):
            for role in roles:
                normalized = NARRATIVE_ALIASES.get(_norm(role).lower(), _norm(role).lower())
                if normalized:
                    normalized_roles.append(normalized)
        mapped_slides.append({
            "slide": index, "id": slide_id or None, "title": _norm(slide.get("title")),
            "claim": claim, "claim_status": claim_status,
            "claim_verification": {
                "status": claim_status,
                "verified_source_count": sum(source["source_content_verified"] for source in sources_out),
                "textually_supported_source_count": sum(
                    source["content_verification"].get("claim_text_support") == "textually_supported"
                    for source in sources_out),
                "semantic_entailment": "unverified",
                "scope": "same-page textual containment only; semantic entailment and scientific truth remain unverified",
            },
            "sources": sources_out, "figure": figure_out,
            "notes": notes, "narrative_roles": normalized_roles,
            "notes_exactly_repeat_body": bool(notes and notes in _body_candidates(slide)),
        })

    version = _norm(meta.get("version") or (plan.get("version") if isinstance(plan, dict) else None))
    if not version:
        fail("version", "version metadata is required at meta.version (or top-level version)")
    history = plan.get("change_records", plan.get("versions")) if isinstance(plan, dict) else None
    if history is not None and not isinstance(history, list):
        fail("version", "change_records/versions must be an array when supplied")
    elif isinstance(history, list):
        for history_index, record in enumerate(history, 1):
            if not isinstance(record, dict):
                fail("version", "version history entry %d must be an object" % history_index)

    if isinstance(plan, dict) and "slide_count" in meta:
        try:
            declared = int(meta["slide_count"])
            if declared != len(slides):
                fail("slide_count", "meta.slide_count %d != actual slide count %d" % (declared, len(slides)))
        except (TypeError, ValueError):
            fail("slide_count", "meta.slide_count must be an integer")
    limit = None
    for container, key in ((meta, "max_slides"), (meta, "max_slide_count"), (meta, "page_limit"),
                           (plan, "max_slides"), (plan, "slide_limit"), (plan, "page_limit")):
        if isinstance(container, dict) and container.get(key) not in (None, ""):
            limit = container[key]
            break
    if limit is not None:
        try:
            maximum = int(limit)
            if maximum < 1:
                fail("slide_count", "slide limit must be positive")
            elif len(slides) > maximum:
                fail("slide_count", "slide count %d exceeds limit %d" % (len(slides), maximum))
        except (TypeError, ValueError):
            fail("slide_count", "slide limit must be an integer")

    narrative_config = _narrative_config(plan)
    if narrative_config and narrative_config.get("invalid"):
        fail("narrative", "narrative_checks must be a boolean or object", code="narrative_mapping_invalid")
    narrative = _validate_narrative(narrative_config, mapped_slides, fail, warn) if narrative_config else {
        "status": "not_requested", "required_aspects": list(NARRATIVE_ASPECTS), "coverage": {},
    }

    if required and not mapped_slides:
        fail("required_evidence", "required evidence cannot pass with no valid mapped slide/claim",
             code="required_evidence_unverified", claim_status="unverified")

    errors = [dict(error, check=name) for name in CHECK_NAMES for error in checks[name]["errors"]]
    claim_statuses = [slide["claim_status"] for slide in mapped_slides]
    status_counts = {status: claim_statuses.count(status) for status in
                     ("textually_supported", "partially_textually_supported",
                      "anchors_verified_semantics_unverified", "unsupported", "unverified")}
    if not modern_plan:
        verification_mode = "legacy_structure_only"
    elif required:
        verification_mode = "required_source_content"
    else:
        verification_mode = "optional_source_content"
    content_pass = bool(mapped_slides) and modern_plan and all(
        status == "textually_supported" for status in claim_statuses)
    content_records = [source["content_verification"] for slide in mapped_slides for source in slide["sources"]]
    anchors_pass = bool(content_records) and modern_plan and all(
        record["status"] == "anchors_verified" for record in content_records)
    if errors:
        validation_status = "fail"
    elif verification_mode == "legacy_structure_only":
        validation_status = "legacy_structure_only"
    elif content_pass and narrative["status"] in ("pass", "not_requested"):
        validation_status = "pass"
    else:
        validation_status = "partial"
    all_pass = not errors and (verification_mode == "legacy_structure_only" or content_pass)
    return {
        "schema_version": "2.1",
        "plan": os.path.abspath(plan_path) if plan_path else None,
        "root": os.path.abspath(root) if root else None,
        "all_pass": all_pass,
        "validation_status": validation_status,
        "verification_mode": verification_mode,
        "source_content_verified": anchors_pass,
        "anchors_verified": anchors_pass,
        "textual_support_verified": content_pass,
        "required_evidence": required,
        "summary": {
            "slide_count": len(mapped_slides),
            "source_count": sum(len(slide["sources"]) for slide in mapped_slides),
            "error_count": len(errors), "warning_count": len(warnings),
            "claim_status_counts": status_counts,
        },
        "checks": checks, "errors": errors, "warnings": warnings,
        "slides": mapped_slides, "narrative_checks": narrative,
        "semantic_entailment": "unverified",
        "scientific_content_verified": False,
        "scope_note": (
            "anchors_verified covers only declared quote/page/number/label checks. textually_supported additionally "
            "requires the complete normalized claim inside a same-page evidence_quote or explicit claim_quote. "
            "all_pass requires that textual support in every modern plan; legacy_structure_only remains compatibility-only. "
            "semantic_entailment is always unverified and scientific truth or visual correctness is never established."
        ),
    }


def _read_json(path):
    with open(path, "r", encoding="utf-8-sig") as handle:
        return json.load(handle)


def _write_json(path, value):
    target = os.path.abspath(path)
    parent = os.path.dirname(target)
    if parent:
        os.makedirs(parent, exist_ok=True)
    temporary = target + ".tmp"
    with open(temporary, "w", encoding="utf-8") as handle:
        json.dump(value, handle, ensure_ascii=False, indent=2, allow_nan=False)
        handle.write("\n")
    os.replace(temporary, target)


def _valid_fixture(root):
    source = {
        "source": "paper.txt", "page": 1, "locator": "p.1 Results Fig.1",
        "evidence_quote": "Response was 12.5 units.", "expected_numbers": [12.5],
        "figure": "Fig.1",
    }
    return {
        "evidence_requirements": {"source_content": "required"},
        "meta": {"title": "Synthetic", "audience": "test", "duration_min": 4,
                 "slide_count": 1, "max_slides": 2, "version": "v1"},
        "version": "v1", "change_records": [],
        "slides": [{
            "id": "result-01", "type": "content", "layout": "Title and Content",
            "title": "Synthetic result", "bullets": ["A short visible point"],
            "claim": "Response was 12.5 units.",
            "sources": [source],
            "figure": {"path": "figure.png", "origin": "paper_figure", "caption": "Synthetic Fig.1"},
            "notes": "Explain the test setup and transition without reading the bullet.",
        }],
    }


def _self_test():
    with tempfile.TemporaryDirectory(prefix="evidence_map_selftest_") as tmp:
        with open(os.path.join(tmp, "paper.txt"), "w", encoding="utf-8") as handle:
            handle.write("Synthetic Results\nResponse was 12.5 units.\nFig. 1 Synthetic response.\n")
        with open(os.path.join(tmp, "figure.png"), "w", encoding="utf-8") as handle:
            handle.write("synthetic fixture\n")
        plan = _valid_fixture(tmp)
        good = validate_plan(plan, root=tmp)
        assert good["all_pass"], good
        assert good["source_content_verified"] is True
        assert good["slides"][0]["claim_status"] == "textually_supported"
        assert good["slides"][0]["sources"][0]["content_verification"]["status"] == "anchors_verified"
        assert good["semantic_entailment"] == "unverified"
        assert good["scientific_content_verified"] is False
        aliased = copy.deepcopy(plan)
        aliased["slides"][0]["evidence"] = aliased["slides"][0].pop("sources")
        assert validate_plan(aliased, root=tmp)["all_pass"]
        bad = copy.deepcopy(plan)
        bad["slides"][0].pop("id")
        bad["slides"][0]["claim"] = ""
        bad["slides"][0]["notes"] = "A short visible point"
        bad["slides"][0]["sources"] *= 2
        bad["meta"]["max_slides"] = 0
        bad_report = validate_plan(bad, root=tmp)
        assert not bad_report["all_pass"]
        failed = {error["check"] for error in bad_report["errors"]}
        assert {"stable_ids", "claims", "locators", "notes", "slide_count"} <= failed, bad_report
        wrong_number = copy.deepcopy(plan)
        wrong_number["slides"][0]["sources"][0]["expected_numbers"] = [99]
        wrong_report = validate_plan(wrong_number, root=tmp)
        assert not wrong_report["all_pass"]
        assert any(error["code"] == "expected_numbers_missing" for error in wrong_report["errors"])
        unrelated = copy.deepcopy(plan)
        unrelated["slides"][0]["claim"] = "Treatment improves survival"
        unrelated_report = validate_plan(unrelated, root=tmp)
        assert not unrelated_report["all_pass"]
        assert unrelated_report["slides"][0]["claim_status"] == "anchors_verified_semantics_unverified"
        assert unrelated_report["semantic_entailment"] == "unverified"
        negated = copy.deepcopy(unrelated)
        with open(os.path.join(tmp, "negated.txt"), "w", encoding="utf-8") as handle:
            handle.write("Treatment did not improve survival.\nResponse was 12.5 units.\nFig. 1 Synthetic response.\n")
        negated["slides"][0]["sources"][0].update({
            "source": "negated.txt", "evidence_quote": "Treatment did not improve survival."})
        negated_report = validate_plan(negated, root=tmp)
        assert not negated_report["all_pass"]
        assert negated_report["slides"][0]["claim_status"] == "unsupported"
        assert any(error["code"] == "negation_mismatch" for error in negated_report["errors"])
        for invalid in ("1,2", "12,34", "1,234,56"):
            malformed = copy.deepcopy(plan)
            malformed["slides"][0]["sources"][0]["expected_numbers"] = [invalid]
            malformed_report = validate_plan(malformed, root=tmp)
            assert not malformed_report["all_pass"]
            assert any(error["code"] == "invalid_number_syntax" for error in malformed_report["errors"])
        legacy = {
            "meta": {"version": "old", "slide_count": 1},
            "slides": [{"id": "old", "claim": "legacy", "notes": "transition",
                        "sources": [{"source": "paper.txt", "locator": "p.1", "quote": "not checked in legacy"}]}],
        }
        legacy_report = validate_plan(legacy, root=tmp)
        assert legacy_report["all_pass"] and legacy_report["verification_mode"] == "legacy_structure_only"
        assert legacy_report["warnings"]
        pdf_plan = copy.deepcopy(plan)
        pdf_plan["slides"][0]["sources"][0]["source"] = "paper.pdf"
        with open(os.path.join(tmp, "paper.pdf"), "w", encoding="utf-8") as handle:
            handle.write("not a real PDF\n")
        with mock.patch.object(shutil, "which", return_value=None), \
                mock.patch.dict(os.environ, {"PDFTOTEXT": ""}):
            unavailable = validate_plan(pdf_plan, root=tmp)
        assert not unavailable["all_pass"]
        assert unavailable["slides"][0]["claim_status"] == "unverified"
        content = unavailable["slides"][0]["sources"][0]["content_verification"]
        assert content["status"] == "unexecuted" and content["extraction_status"] == "unexecuted"
        out = os.path.join(tmp, "evidence_map.json")
        _write_json(out, bad_report)
        assert _read_json(out)["all_pass"] is False
    print("SELF-TEST PASSED: structure, strict textual support, negation/number guards, legacy mode, required/unexecuted PDF")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="Validate slide-plan evidence and write evidence_map.json")
    parser.add_argument("--self-test", action="store_true")
    subparsers = parser.add_subparsers(dest="command")
    validate = subparsers.add_parser("validate", help="validate a slide plan")
    validate.add_argument("--plan", required=True, help="input plan JSON")
    validate.add_argument("--out", required=True, help="output evidence_map JSON")
    validate.add_argument("--root", default=None, help="root for source files and content verification")
    args = parser.parse_args(argv)
    if args.self_test:
        return _self_test()
    if args.command != "validate":
        parser.print_help()
        return 2
    try:
        plan = _read_json(args.plan)
        if args.root is not None and not os.path.isdir(args.root):
            print(json.dumps({"error": "root is not a directory: %s" % args.root}, ensure_ascii=False), file=sys.stderr)
            return 2
        report = validate_plan(plan, root=args.root, plan_path=args.plan)
        _write_json(args.out, report)
        print(json.dumps({"out": os.path.abspath(args.out), "all_pass": report["all_pass"],
                          "validation_status": report["validation_status"],
                          "source_content_verified": report["source_content_verified"],
                          "textual_support_verified": report["textual_support_verified"],
                          "error_count": report["summary"]["error_count"],
                          "semantic_entailment": "unverified",
                          "scientific_content_verified": False}, ensure_ascii=False, indent=2))
        return 0 if report["all_pass"] else 1
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
