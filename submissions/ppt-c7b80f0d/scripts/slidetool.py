#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Evidence-mapped academic presentation builder for BUCT Period-2 slide packages.

Commands
  inspect --pptx FILE
  build   --plan plan.json --template tpl.pptx --out deck.pptx [--start start.pptx]
  adapt   --start start.pptx --plan plan.json --out deck.pptx
  audit   --pptx deck.pptx --plan plan.json [--out audit.json]
  render  --pptx deck.pptx --outdir previews [--dpi 110]
  --self-test

Requires python-pptx. Rendering (PDF/PNG previews) needs LibreOffice (soffice) + pdftoppm;
if unavailable the tool reports it honestly instead of pretending a preview exists.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import unicodedata

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import verify_contract as vk  # noqa: E402


def _pptx():
    try:
        from pptx import Presentation  # type: ignore
        from pptx.util import Inches, Pt, Emu  # type: ignore
        from pptx.enum.shapes import PP_PLACEHOLDER  # type: ignore
        return Presentation, Inches, Pt, Emu, PP_PLACEHOLDER
    except Exception as e:
        raise RuntimeError("python-pptx is required: %s" % e)


# ----------------------------------------------------------------------------- helpers
def _slide_title(slide):
    _, _, _, _, PP = _pptx()
    for sh in slide.shapes:
        if sh.is_placeholder and sh.placeholder_format.type in (PP.TITLE, PP.CENTER_TITLE):
            return (sh.text_frame.text or "").strip()
    for sh in slide.shapes:
        if sh.has_text_frame and (sh.text_frame.text or "").strip():
            return sh.text_frame.text.strip().splitlines()[0]
    return ""


def _visible_text(slide):
    parts = []
    for sh in slide.shapes:
        if sh.has_text_frame:
            t = sh.text_frame.text.strip()
            if t:
                parts.append(t)
        if getattr(sh, "has_table", False) and sh.has_table:
            for row in sh.table.rows:
                for cell in row.cells:
                    if cell.text.strip():
                        parts.append(cell.text.strip())
    return "\n".join(parts)


def _slide_notes(slide):
    try:
        if slide.has_notes_slide:
            tf = slide.notes_slide.notes_text_frame
            return (tf.text or "").strip() if tf is not None else ""
    except Exception:
        pass
    return ""


def _delete_all_slides(prs):
    xml_slides = prs.slides._sldIdLst
    for sld in list(xml_slides):
        rId = sld.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id")
        xml_slides.remove(sld)
        try:
            prs.part.drop_rel(rId)
        except Exception:
            pass


def _delete_slide_at(prs, idx):
    xml_slides = prs.slides._sldIdLst
    slides = list(xml_slides)
    if idx < 0 or idx >= len(slides):
        return False
    sld = slides[idx]
    rId = sld.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id")
    xml_slides.remove(sld)
    try:
        prs.part.drop_rel(rId)
    except Exception:
        pass
    return True


def _pick_layout(prs, name=None):
    layouts = list(prs.slide_layouts)
    if not layouts:
        raise ValueError("presentation has no slide layouts")
    if name:
        target = name.strip().lower()
        for lay in layouts:
            if lay.name.strip().lower() == target:
                return lay
        available = ", ".join(repr(lay.name) for lay in layouts)
        raise ValueError("layout %r not found; available layouts: %s" % (name, available))
    for lay in layouts:
        if "title" in lay.name.lower() and "content" in lay.name.lower():
            return lay
    return layouts[0]


def _placeholder_by_type(slide, types):
    _, _, _, _, PP = _pptx()
    for sh in slide.placeholders:
        if sh.placeholder_format.type in types:
            return sh
    return None


def _content_box(prs):
    sw, sh = prs.slide_width, prs.slide_height
    inch = 914400
    left = int(0.6 * inch)
    top = int(1.45 * inch)
    width = sw - int(1.2 * inch)
    height = sh - top - int(0.75 * inch)
    return left, top, width, height


def _set_bullets(text_frame, bullets, font_size=None, font_name=None):
    tf = text_frame
    tf.clear()
    tf.word_wrap = True
    first = True
    for b in bullets or []:
        text = b.get("text") if isinstance(b, dict) else str(b)
        level = int(b.get("level", 0)) if isinstance(b, dict) else 0
        p = tf.paragraphs[0] if first else tf.add_paragraph()
        first = False
        p.text = text
        p.level = level
        if font_size:
            for r in p.runs:
                r.font.size = font_size
        if font_name:
            for r in p.runs:
                r.font.name = font_name


def _fill_placeholders(slide, spec, prs, font_name=None):
    """Fill title/subtitle/body placeholders, clearing stale starter text."""
    _, Inches, Pt, _, PP = _pptx()
    title_ph = _placeholder_by_type(slide, (PP.TITLE, PP.CENTER_TITLE))
    if title_ph is None:
        raise ValueError("layout %r has no title placeholder" % slide.slide_layout.name)
    title_ph.text_frame.text = str(spec.get("title") or "")
    subtitle_ph = _placeholder_by_type(slide, (PP.SUBTITLE,))
    if subtitle_ph is not None:
        subtitle_ph.text_frame.text = str(spec.get("subtitle") or "")
    bullets = spec.get("bullets") or []
    body_ph = _placeholder_by_type(slide, (PP.BODY, PP.OBJECT, PP.SUBTITLE))
    # A title-slide subtitle is not a body unless bullets were explicitly requested.
    if body_ph is not None and (body_ph is not subtitle_ph or "bullets" in spec):
        _set_bullets(body_ph.text_frame, bullets,
                     font_size=Pt(16 if spec.get("font_size") is None else spec["font_size"]),
                     font_name=font_name)
    elif bullets:
        # No body placeholder: add an editable textbox inside the content area.
        left, top, width, height = _content_box(prs)
        tb = slide.shapes.add_textbox(left, top, int(width * 0.62), height)
        _set_bullets(tb.text_frame, bullets, font_size=Pt(16), font_name=font_name)
    # Evidence footer (page-level source locators, small text).
    ev = spec.get("evidence") or []
    if ev:
        locs = []
        for e in ev:
            loc = e.get("locator") or e.get("source") or ""
            if loc and loc not in locs:
                locs.append(loc)
        if locs:
            left, top, width, height = _content_box(prs)
            tb = slide.shapes.add_textbox(left, top + height + Inches(0.02), width, Inches(0.3))
            tb.name = "Evidence Locator Footer"
            tf = tb.text_frame
            tf.word_wrap = True
            p = tf.paragraphs[0]
            p.text = "源: " + "; ".join(locs)
            for r in p.runs:
                r.font.size = Pt(9)
                if font_name:
                    r.font.name = font_name
    # Figure
    fig = spec.get("figure")
    if isinstance(fig, str):
        fig = {"path": fig}
    if isinstance(fig, dict) and fig.get("path"):
        fig_path = fig["path"]
        if not os.path.isfile(fig_path):
            raise FileNotFoundError("figure file not found: %s" % fig_path)
        from PIL import Image  # Pillow is a dependency of python-pptx
        left, top, width, height = _content_box(prs)
        has_bullets = bool(bullets)
        if has_bullets:
            if body_ph is not None:
                # Reserve the right column for the figure instead of overlaying the body.
                left, top, width, height = (int(body_ph.left), int(body_ph.top),
                                            int(body_ph.width), int(body_ph.height))
                body_ph.width = int(width * 0.60)
                # python-pptx 1.0.x can materialize an inherited cy="0" when only width is set.
                body_ph.height = height
            fleft = left + int(width * 0.62)
            fwidth = int(width * 0.38)
        else:
            fleft = left
            fwidth = width
        fheight = int(height * 0.82) if fig.get("caption") else height
        try:
            with Image.open(fig_path) as im:
                iw, ih = im.size
            if iw <= 0 or ih <= 0:
                raise ValueError("image has invalid dimensions")
            scale = min(fwidth / iw, fheight / ih)
            pw, phh = int(iw * scale), int(ih * scale)
            px = fleft + (fwidth - pw) // 2
            py = top + (fheight - phh) // 2
            pic = slide.shapes.add_picture(fig_path, px, py, width=pw, height=phh)
            pic.name = "Evidence Figure"
            if fig.get("caption"):
                tb = slide.shapes.add_textbox(fleft, top + fheight + Inches(0.02), fwidth, Inches(0.35))
                tb.name = "Evidence Figure Caption"
                tf = tb.text_frame
                tf.word_wrap = True
                tf.paragraphs[0].text = str(fig["caption"])
                for r in tf.paragraphs[0].runs:
                    r.font.size = Pt(9)
                    if font_name:
                        r.font.name = font_name
        except Exception as exc:
            raise ValueError("could not embed figure %s: %s" % (fig_path, exc)) from exc
    # Always write notes so adapting a starter cannot retain a stale script.
    slide.notes_slide.notes_text_frame.text = str(spec.get("notes") or "")
    return slide


# ----------------------------------------------------------------------------- inspect
def cmd_inspect(args):
    Presentation, _, _, _, PP = _pptx()
    prs = Presentation(args.pptx)
    out = {"file": args.pptx, "slide_width_in": round(prs.slide_width / 914400, 2),
           "slide_height_in": round(prs.slide_height / 914400, 2),
           "slide_count": len(prs.slides._sldIdLst), "masters": [], "slides": []}
    for mi, master in enumerate(prs.slide_masters):
        m = {"index": mi, "name": master.name if hasattr(master, "name") else "master_%d" % mi, "layouts": []}
        for lay in master.slide_layouts:
            m["layouts"].append({"name": lay.name,
                                 "placeholders": [{"idx": p.placeholder_format.idx, "type": str(p.placeholder_format.type),
                                                   "name": p.name} for p in lay.placeholders]})
        out["masters"].append(m)
    for si, slide in enumerate(prs.slides):
        out["slides"].append({"index": si, "layout": slide.slide_layout.name, "title": _slide_title(slide),
                              "shape_count": len(slide.shapes),
                              "shapes": [{"name": sh.name, "type": str(sh.shape_type),
                                          "has_text": bool(sh.has_text_frame and sh.text_frame.text.strip())}
                                         for sh in slide.shapes]})
    text = json.dumps(out, ensure_ascii=False, indent=2)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(text + "\n")
    print(text)
    return 0


# ----------------------------------------------------------------------------- build / adapt
def _add_slides(prs, plan, font_name=None):
    slides_out = []
    for i, spec in enumerate(plan.get("slides") or []):
        lay = _pick_layout(prs, spec.get("layout"))
        slide = prs.slides.add_slide(lay)
        _fill_placeholders(slide, spec, prs, font_name=font_name)
        slides_out.append(slide)
    # Q&A backup slides from plan["qa"]
    qa = plan.get("qa") or []
    if qa:
        lay = _pick_layout(prs, plan.get("qa_layout") or "Title and Content")
        for q in qa:
            if isinstance(q, str):
                q = {"question": q, "answer": ""}
            slide = prs.slides.add_slide(lay)
            spec = {"title": "Q&A 备答: " + str(q.get("question", ""))[:80],
                    "bullets": [{"text": q.get("answer", "")}, {"text": "依据: " + str(q.get("evidence", ""))}] if q.get("evidence") else [{"text": q.get("answer", "")}],
                    "notes": "备答页（隐藏，不占正式页数）。回答要点：" + str(q.get("answer", ""))}
            _fill_placeholders(slide, spec, prs, font_name=font_name)
            try:
                slide._element.set("show", "0")  # hidden backup slide
            except Exception:
                pass
            slides_out.append(slide)
    return slides_out


def _read_plan_with_figures(plan_path, root=None):
    """Resolve relative figure paths against --root or the plan directory, never CWD."""
    plan = vk.read_json(plan_path)
    base = os.path.abspath(root) if root else os.path.dirname(os.path.abspath(plan_path))
    for spec in plan.get("slides") or []:
        if not isinstance(spec, dict):
            continue
        figure = spec.get("figure")
        if isinstance(figure, str):
            figure = {"path": figure}
            spec["figure"] = figure
        if isinstance(figure, dict) and figure.get("path"):
            path = str(figure["path"])
            if not os.path.isabs(path) and not re.match(r"^[a-z][a-z0-9+.-]*://", path, re.I):
                figure["path"] = os.path.abspath(os.path.join(base, path))
    return plan


def cmd_build(args):
    Presentation, _, _, _, _ = _pptx()
    prs = Presentation(args.template)
    if not args.keep_template_slides:
        _delete_all_slides(prs)
    plan = _read_plan_with_figures(args.plan, getattr(args, "root", None))
    font_name = (plan.get("meta") or {}).get("font")
    _add_slides(prs, plan, font_name=font_name)
    out = os.path.abspath(args.out)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    prs.save(out)
    info = {"out": out, "slides_total": len(prs.slides._sldIdLst), "slides_plan": len(plan.get("slides") or []),
            "qa_backup_slides": len(plan.get("qa") or []), "template": args.template}
    print(json.dumps(info, ensure_ascii=False, indent=2))
    return 0


def cmd_adapt(args):
    Presentation, _, _, _, _ = _pptx()
    prs = Presentation(args.start)
    plan = _read_plan_with_figures(args.plan, getattr(args, "root", None))
    specs = plan.get("slides") or []
    font_name = (plan.get("meta") or {}).get("font")
    n_existing = len(prs.slides._sldIdLst)
    # edit existing slides in place (keep non-text shapes such as pictures/charts)
    for i, slide in enumerate(list(prs.slides)):
        if i >= len(specs):
            break
        spec = specs[i]
        _fill_placeholders(slide, spec, prs, font_name=font_name)
    # remove extra slides if plan covers fewer
    extra = []
    while len(prs.slides._sldIdLst) > len(specs):
        idx = len(prs.slides._sldIdLst) - 1
        _delete_slide_at(prs, idx)
        extra.append(idx)
    # append missing slides (and QA backup)
    if n_existing < len(specs):
        remaining = dict(plan)
        remaining["slides"] = specs[n_existing:]
        _add_slides(prs, remaining, font_name=font_name)
    else:
        qa = plan.get("qa") or []
        if qa:
            _add_slides(prs, {"slides": [], "qa": qa, "qa_layout": plan.get("qa_layout")}, font_name=font_name)
    out = os.path.abspath(args.out)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    prs.save(out)
    print(json.dumps({"out": out, "start_slides": n_existing, "plan_slides": len(specs),
                      "slides_total": len(prs.slides._sldIdLst), "deleted_extra_slides": extra},
                     ensure_ascii=False, indent=2))
    return 0


# ----------------------------------------------------------------------------- audit
def _tokens(s):
    """Tokenize Latin words and Chinese bigrams; whole Chinese sentences are not tokens."""
    text = (s or "").lower()
    tokens = set(re.findall(r"[a-z0-9]+", text))
    for run in re.findall(r"[\u4e00-\u9fff]+", text):
        if len(run) == 1:
            tokens.add(run)
        else:
            tokens.update(run[i:i + 2] for i in range(len(run) - 1))
    return tokens


def _jaccard(a, b):
    if not a or not b:
        return 0.0
    return len(a & b) / float(len(a | b))


def _norm_text(s):
    return " ".join((s or "").split())


def _picture_digests(slide):
    digests = set()
    for shape in slide.shapes:
        if shape.shape_type == 13 or shape.__class__.__name__ == "Picture":
            try:
                digests.add(hashlib.sha256(shape.image.blob).hexdigest())
            except Exception:
                pass
    return digests


def _text_em(text):
    width = 0.0
    for char in text:
        if char.isspace():
            width += 0.28
        elif unicodedata.east_asian_width(char) in ("W", "F"):
            width += 1.0
        elif char.isupper():
            width += 0.65
        else:
            width += 0.54
    return width


def _layout_risks(slide, prs):
    """Conservative static text-fit checks; not a substitute for rendered inspection."""
    _, _, _, _, PP = _pptx()
    risks = []
    for shape in slide.shapes:
        if not shape.has_text_frame or not shape.text_frame.text.strip():
            continue
        if (shape.left < 0 or shape.top < 0 or
                shape.left + shape.width > prs.slide_width or
                shape.top + shape.height > prs.slide_height):
            risks.append("text shape %r extends outside slide bounds" % shape.name)
        tf = shape.text_frame
        is_title = bool(shape.is_placeholder and
                        shape.placeholder_format.type in (PP.TITLE, PP.CENTER_TITLE))
        width_pt = (shape.width - (tf.margin_left or 0) - (tf.margin_right or 0)) / 12700.0
        height_pt = (shape.height - (tf.margin_top or 0) - (tf.margin_bottom or 0)) / 12700.0
        if width_pt <= 0 or height_pt <= 0:
            risks.append("text shape %r has no usable text area" % shape.name)
            continue
        used_pt = 0.0
        horizontal_overflow = False
        for p in tf.paragraphs:
            sizes = [r.font.size.pt for r in p.runs if r.font.size is not None]
            font_pt = max(sizes) if sizes else (32.0 if is_title else 18.0)
            spacing = p.line_spacing
            if spacing is not None and hasattr(spacing, "pt"):
                line_height = spacing.pt
            elif isinstance(spacing, float):
                line_height = font_pt * spacing
            else:
                line_height = font_pt * 1.20
            usable_width = max(width_pt - p.level * 18.0, font_pt)
            lines = 0
            for explicit_line in (p.text or "").splitlines() or [""]:
                em = _text_em(explicit_line)
                if tf.word_wrap is False and em * font_pt > usable_width:
                    horizontal_overflow = True
                lines += max(1, int(math.ceil(em * font_pt / usable_width)))
            used_pt += lines * line_height
            if p.space_before is not None:
                used_pt += p.space_before.pt
            if p.space_after is not None:
                used_pt += p.space_after.pt
        if horizontal_overflow:
            risks.append("text shape %r may exceed its width (word_wrap is off)" % shape.name)
        if used_pt > height_pt + 2.0:
            risks.append("text shape %r may overflow vertically (estimated %.0fpt > %.0fpt)" %
                         (shape.name, used_pt, height_pt))
    return risks


def audit_deck(pptx_path, plan, audit_out=None):
    Presentation, _, _, _, _ = _pptx()
    prs = Presentation(pptx_path)
    errors, warnings = [], []
    meta = plan.get("meta") or {}
    specs = plan.get("slides") or []
    for field in ("title", "audience", "duration_min", "slide_count"):
        if meta.get(field) in (None, ""):
            errors.append("meta.%s is required" % field)
    all_slides = list(prs.slides)
    visible, backup = [], []
    for s in all_slides:
        hidden = s._element.get("show") in ("0", "false", "False")
        (backup if hidden else visible).append(s)
    if meta.get("slide_count") is not None:
        try:
            expected_count = int(meta["slide_count"])
            if len(visible) != expected_count:
                errors.append("visible slide count %d != meta.slide_count %d" %
                              (len(visible), expected_count))
        except (TypeError, ValueError):
            errors.append("meta.slide_count must be an integer")
    if len(visible) != len(specs):
        errors.append("visible slide count %d != plan slides %d" % (len(visible), len(specs)))
    dur = meta.get("duration_min")
    pace = None
    if dur not in (None, ""):
        try:
            dur_value = float(dur)
            if dur_value <= 0:
                errors.append("meta.duration_min must be positive")
            else:
                pace = len(visible) / dur_value
                if pace > 2.0 or pace < 0.25:
                    warnings.append("slide pace %.2f slides/min outside 0.25–2.0 for %s min" %
                                    (pace, dur))
        except (TypeError, ValueError):
            errors.append("meta.duration_min must be numeric")
    per_slide = []
    notes_dup = 0
    evidence_missing = 0
    layout_risk_slides = 0
    for i, s in enumerate(visible):
        t = _slide_title(s)
        vis = _visible_text(s)
        notes = _slide_notes(s)
        spec = specs[i] if i < len(specs) else {}
        if not t:
            errors.append("slide %d has no title" % (i + 1))
        expected_title = _norm_text(str(spec.get("title") or ""))
        if expected_title and _norm_text(t) != expected_title:
            errors.append("slide %d title does not match plan" % (i + 1))
        planned_layout = spec.get("layout")
        if planned_layout and s.slide_layout.name.strip().lower() != planned_layout.strip().lower():
            warnings.append("slide %d layout %r differs from planned %r (adapt may preserve starter layouts)" %
                            (i + 1, s.slide_layout.name, planned_layout))
        if spec.get("type") == "content" and not _norm_text(str(spec.get("claim") or "")):
            warnings.append("slide %d has no page-level claim in plan" % (i + 1))
        if not notes:
            warnings.append("slide %d has no speaker notes" % (i + 1))
        expected_notes = _norm_text(str(spec.get("notes") or ""))
        if expected_notes and _norm_text(notes) != expected_notes:
            errors.append("slide %d speaker notes do not match plan" % (i + 1))
        for bullet in spec.get("bullets") or []:
            bullet_text = bullet.get("text") if isinstance(bullet, dict) else str(bullet)
            if _norm_text(str(bullet_text or "")) not in _norm_text(vis):
                errors.append("slide %d planned bullet is not visible on deck: %s" %
                              (i + 1, _norm_text(str(bullet_text or ""))))
        j = _jaccard(_tokens(notes), _tokens(vis))
        if notes and j >= 0.55:
            notes_dup += 1
            warnings.append("slide %d notes overlap slide text (Jaccard=%.2f)" % (i + 1, j))
        ev = spec.get("evidence") or []
        is_backup_title = spec.get("type") in ("title", "closing", "section")
        if i > 0 and ev == [] and not is_backup_title:
            evidence_missing += 1
            warnings.append("slide %d has no evidence locator in plan" % (i + 1))
        for evidence in ev:
            if not isinstance(evidence, dict):
                errors.append("slide %d evidence entries must be objects" % (i + 1))
                continue
            locator = _norm_text(str(evidence.get("locator") or evidence.get("source") or ""))
            if not locator:
                errors.append("slide %d has an empty evidence locator" % (i + 1))
            elif locator not in _norm_text(vis):
                errors.append("slide %d evidence locator is not visible on deck: %s" % (i + 1, locator))
        img_count = sum(1 for sh in s.shapes if sh.shape_type == 13 or sh.__class__.__name__ == "Picture")
        fig = spec.get("figure")
        if fig:
            fig_path = fig.get("path") if isinstance(fig, dict) else fig
            if fig_path and os.path.isfile(fig_path):
                with open(fig_path, "rb") as f:
                    expected_digest = hashlib.sha256(f.read()).hexdigest()
                if expected_digest not in _picture_digests(s):
                    errors.append("slide %d specified figure is not embedded: %s" % (i + 1, fig_path))
            elif img_count == 0:
                errors.append("slide %d figure not embedded: %s" % (i + 1, fig_path or "unnamed figure"))
            else:
                warnings.append("slide %d figure source is unavailable; image identity not hash-verified" % (i + 1))
        risks = _layout_risks(s, prs)
        if risks:
            layout_risk_slides += 1
            for risk in risks:
                warnings.append("slide %d %s; static estimate, verify with render" % (i + 1, risk))
        per_slide.append({"slide": i + 1, "title": t, "layout": s.slide_layout.name,
                          "notes_chars": len(notes), "notes_jaccard": round(j, 3),
                          "evidence_count": len(ev), "images": img_count, "layout_risks": risks})
    qa_expected = len(plan.get("qa") or [])
    if len(backup) != qa_expected:
        errors.append("hidden backup slide count %d != plan qa %d" % (len(backup), qa_expected))
    stats = {"visible_slides": len(visible), "backup_slides": len(backup), "pace_slides_per_min": pace,
             "notes_duplicate_slides": notes_dup, "slides_without_evidence": evidence_missing,
             "layout_risk_slides": layout_risk_slides, "per_slide": per_slide}
    report = {"ok": not errors, "errors": errors, "warnings": warnings, "stats": stats,
              "layout_check": "static heuristic only; rendered visual inspection is still required"}
    if audit_out:
        vk.write_json(audit_out, report)
    return report


def cmd_audit(args):
    plan = _read_plan_with_figures(args.plan, getattr(args, "root", None))
    rep = audit_deck(args.pptx, plan, audit_out=args.out)
    print(json.dumps(rep, ensure_ascii=False, indent=2))
    return 0 if rep["ok"] else 1


# ----------------------------------------------------------------------------- render
def _find_soffice():
    for name in ("soffice", "soffice.exe", "libreoffice"):
        p = shutil.which(name)
        if p:
            return p
    for cand in (r"C:\Program Files\LibreOffice\program\soffice.exe",
                 r"C:\Program Files (x86)\LibreOffice\program\soffice.exe",
                 "/usr/bin/soffice", "/usr/lib/libreoffice/program/soffice", "/opt/libreoffice/program/soffice"):
        if os.path.exists(cand):
            return cand
    return None


def render_deck(pptx_path, out_dir, dpi=110):
    os.makedirs(out_dir, exist_ok=True)
    soffice = _find_soffice()
    res = {"pptx": pptx_path, "outdir": out_dir, "pdf": None, "pngs": [], "tool": None, "errors": []}
    if not soffice:
        res["errors"].append("LibreOffice/soffice not found; cannot render PDF/PNG previews")
        return res
    try:
        subprocess.run([soffice, "--headless", "--convert-to", "pdf", "--outdir", out_dir, pptx_path],
                       check=True, capture_output=True, timeout=240)
        pdf = os.path.join(out_dir, os.path.splitext(os.path.basename(pptx_path))[0] + ".pdf")
        if os.path.exists(pdf):
            res["pdf"] = pdf
            res["tool"] = "soffice"
            pdftoppm = shutil.which("pdftoppm")
            if pdftoppm:
                prefix = os.path.join(out_dir, "slide")
                subprocess.run([pdftoppm, "-png", "-r", str(dpi), pdf, prefix], check=True,
                               capture_output=True, timeout=240)
                res["pngs"] = sorted(os.path.join(out_dir, f) for f in os.listdir(out_dir)
                                     if f.startswith("slide") and f.endswith(".png"))
            else:
                res["errors"].append("pdftoppm not found; PDF only")
        else:
            res["errors"].append("soffice did not produce a PDF")
    except Exception as e:
        res["errors"].append("render failed: %s" % e)
    return res


def cmd_render(args):
    res = render_deck(args.pptx, args.outdir, dpi=args.dpi)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res.get("pdf") and res.get("pngs") and not res.get("errors") else 2


# ----------------------------------------------------------------------------- self-test
def _self_test():
    Presentation, Inches, Pt, _, PP = _pptx()
    tmp = vk.selftest_dir("slidetool_selftest_")
    # --- build template (default template has Title Slide + Title and Content among others)
    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)
    tpl = os.path.join(tmp, "template.pptx")
    prs.save(tpl)
    # synthetic figure
    png = os.path.join(tmp, "fig.png")
    try:
        from PIL import Image, ImageDraw
        im = Image.new("RGB", (640, 400), "white")
        d = ImageDraw.Draw(im)
        d.rectangle([80, 260, 180, 360], fill="#4C72B0")
        d.rectangle([260, 180, 360, 360], fill="#DD8452")
        d.rectangle([440, 100, 540, 360], fill="#55A868")
        im.save(png)
    except Exception:
        pass
    plan = {
        "meta": {"title": "Demo deck", "audience": "lab meeting", "duration_min": 8, "slide_count": 4},
        "slides": [
            {"type": "title", "layout": "Title Slide", "title": "Demo: evidence-mapped talk",
             "subtitle": "Synthetic example (not a formal case)", "notes": "开场 30 秒：说明这是示意材料。",
             "claim": "演示主题", "evidence": []},
            {"type": "content", "layout": "Title and Content", "title": "Background: one claim per slide",
             "bullets": [{"text": "Point A with a number: 12.5", "level": 0}, {"text": "Point B", "level": 1}],
             "claim": "背景结论", "evidence": [{"source": "paper.pdf", "locator": "Fig. 1, p.2", "quote": "..."}],
             "notes": "这页只讲背景，提醒听众关注后面方法部分的对照。", "figure": {"path": png, "caption": "示意数据图（合成）"}},
            {"type": "content", "layout": "Title and Content", "title": "Result: higher response in treated group",
             "bullets": [{"text": "Mean 20.2 vs 12.0", "level": 0}], "claim": "处理组更高",
             "evidence": [{"source": "demo.csv", "locator": "tables/group_tests.csv", "quote": "..."}],
             "notes": "先指柱子再报数字；强调这是合成数据示意。"},
            {"type": "closing", "layout": "Title and Content", "title": "Limitations & next steps",
             "bullets": [{"text": "Small synthetic sample"}, {"text": "Next: real cohort"}], "claim": "边界清楚",
             "evidence": [{"source": "paper.pdf", "locator": "Discussion p.9"}], "notes": "留 1 分钟给提问。"},
        ],
        "qa": [{"question": "Why three groups?", "answer": "To show dose-response; see slide 2.", "evidence": "Fig. 1"}],
    }
    plan_path = os.path.join(tmp, "plan.json")
    vk.write_json(plan_path, plan)
    deck = os.path.join(tmp, "deck.pptx")
    rc = cmd_build(argparse.Namespace(plan=plan_path, template=tpl, out=deck, start=None, keep_template_slides=False))
    assert rc == 0
    rep = audit_deck(deck, plan)
    assert rep["ok"], rep
    assert rep["stats"]["visible_slides"] == 4, rep["stats"]
    assert rep["stats"]["backup_slides"] == 1, rep["stats"]
    # adapt flow: start deck with 2 slides
    prs2 = Presentation()
    prs2.slide_width, prs2.slide_height = Inches(13.333), Inches(7.5)
    s0 = prs2.slides.add_slide(_pick_layout(prs2, "Title Slide"))
    s0.shapes.title.text = "Old title"
    for ph in s0.placeholders:
        if ph.placeholder_format.type == PP.SUBTITLE:
            ph.text_frame.text = "Old subtitle"
    s1 = prs2.slides.add_slide(_pick_layout(prs2, "Title and Content"))
    s1.shapes.title.text = "Old section"
    start = os.path.join(tmp, "start.pptx")
    prs2.save(start)
    adapted = os.path.join(tmp, "adapted.pptx")
    rc = cmd_adapt(argparse.Namespace(start=start, plan=plan_path, out=adapted))
    assert rc == 0
    p3 = Presentation(adapted)
    titles = [_slide_title(s) for s in p3.slides]
    assert "Demo: evidence-mapped talk" in titles, titles
    assert len(p3.slides._sldIdLst) == 5, len(p3.slides._sldIdLst)  # 4 plan + 1 qa backup
    rep2 = audit_deck(adapted, plan)
    assert rep2["ok"], rep2

    # Layout names must be exact; silently choosing another layout breaks the frozen template contract.
    try:
        _pick_layout(prs, "No Such Layout")
        raise AssertionError("unknown layout was silently accepted")
    except ValueError as exc:
        assert "No Such Layout" in str(exc)

    # Figure and body columns must not overlap in the generated deck.
    built = Presentation(deck)
    body = _placeholder_by_type(built.slides[1], (PP.BODY, PP.OBJECT, PP.SUBTITLE))
    figure = next(sh for sh in built.slides[1].shapes if sh.name == "Evidence Figure")
    assert body is not None and body.height > 0 and body.left + body.width <= figure.left

    # Adapt must clear omitted starter text while preserving unrelated embedded pictures.
    clear_prs = Presentation()
    clear_slide = clear_prs.slides.add_slide(_pick_layout(clear_prs, "Title and Content"))
    clear_slide.shapes.title.text = "Stale title"
    clear_body = _placeholder_by_type(clear_slide, (PP.BODY, PP.OBJECT))
    clear_body.text_frame.text = "Stale body"
    clear_slide.shapes.add_picture(png, Inches(8), Inches(1), width=Inches(1))
    clear_start = os.path.join(tmp, "clear_start.pptx")
    clear_prs.save(clear_start)
    clear_plan = {"meta": {"title": "Clear", "audience": "test", "duration_min": 2, "slide_count": 1},
                  "slides": [{"type": "content", "layout": "Title and Content", "title": "Fresh title",
                              "bullets": [], "claim": "fresh", "evidence": [], "notes": "新的口头说明。"}],
                  "qa": []}
    clear_plan_path = os.path.join(tmp, "clear_plan.json")
    vk.write_json(clear_plan_path, clear_plan)
    clear_out = os.path.join(tmp, "clear_adapted.pptx")
    assert cmd_adapt(argparse.Namespace(start=clear_start, plan=clear_plan_path, out=clear_out)) == 0
    cleared = Presentation(clear_out)
    cleared_body = _placeholder_by_type(cleared.slides[0], (PP.BODY, PP.OBJECT))
    assert cleared_body.text_frame.text == "", cleared_body.text_frame.text
    assert sum(1 for sh in cleared.slides[0].shapes if sh.shape_type == 13) == 1

    # Audit must reject deck/plan drift even when some other picture remains on the slide.
    tampered = Presentation(deck)
    target = tampered.slides[1]
    target.shapes.title.text = "Tampered title"
    for shape in list(target.shapes):
        if shape.name == "Evidence Locator Footer" or shape.name == "Evidence Figure":
            shape._element.getparent().remove(shape._element)
    other_png = os.path.join(tmp, "other.png")
    Image.new("RGB", (32, 32), "red").save(other_png)
    target.shapes.add_picture(other_png, Inches(8), Inches(2), width=Inches(1))
    target_body = _placeholder_by_type(target, (PP.BODY, PP.OBJECT, PP.SUBTITLE))
    _set_bullets(target_body.text_frame, ["overflow " * 250], font_size=Pt(16))
    tampered_path = os.path.join(tmp, "tampered.pptx")
    tampered.save(tampered_path)
    bad = audit_deck(tampered_path, plan)
    bad_text = "\n".join(bad["errors"] + bad["warnings"])
    assert not bad["ok"] and "title does not match plan" in bad_text, bad
    assert "evidence locator is not visible" in bad_text, bad
    assert "specified figure is not embedded" in bad_text, bad
    assert "planned bullet is not visible" in bad_text, bad
    assert "may overflow vertically" in bad_text, bad
    assert "讲稿" in _tokens("讲稿")  # Chinese bigrams, not one sentence-sized token

    # On hosts without LibreOffice, rendering must produce no fabricated PDF/PNG.
    if _find_soffice() is None:
        render_res = render_deck(deck, os.path.join(tmp, "preview_without_soffice"))
        assert render_res["pdf"] is None and render_res["pngs"] == [] and render_res["errors"], render_res

    print("SELF-TEST PASSED")
    print("  tmp:", tmp)
    print("  audit stats:", json.dumps({k: v for k, v in rep["stats"].items() if k != "per_slide"}, ensure_ascii=False))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="Evidence-mapped academic presentation toolkit")
    sub = ap.add_subparsers(dest="cmd")
    p = sub.add_parser("inspect"); p.add_argument("--pptx", required=True); p.add_argument("--out", default=None); p.set_defaults(func=cmd_inspect)
    p = sub.add_parser("build")
    p.add_argument("--plan", required=True); p.add_argument("--template", required=True); p.add_argument("--out", required=True)
    p.add_argument("--start", default=None); p.add_argument("--keep-template-slides", action="store_true", help="keep slides already in the template file")
    p.add_argument("--root", default=None, help="root for relative figure paths (default: plan directory)")
    p.set_defaults(func=cmd_build)
    p = sub.add_parser("adapt"); p.add_argument("--start", required=True); p.add_argument("--plan", required=True); p.add_argument("--out", required=True); p.add_argument("--root", default=None, help="root for relative figure paths (default: plan directory)"); p.set_defaults(func=cmd_adapt)
    p = sub.add_parser("audit"); p.add_argument("--pptx", required=True); p.add_argument("--plan", required=True); p.add_argument("--out", default=None); p.add_argument("--root", default=None, help="root for relative figure paths (default: plan directory)"); p.set_defaults(func=cmd_audit)
    p = sub.add_parser("render"); p.add_argument("--pptx", required=True); p.add_argument("--outdir", required=True); p.add_argument("--dpi", type=int, default=110); p.set_defaults(func=cmd_render)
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
