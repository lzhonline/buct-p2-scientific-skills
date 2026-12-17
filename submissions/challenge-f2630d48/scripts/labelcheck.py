#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Build a literal label plan and audit Agent-supplied visual observations.

No translation or OCR is performed.  ``plan`` copies replacement/bilingual text
from case.json, JSON task files, JSON fenced blocks, or explicit Markdown tables.
``verify`` compares Unicode strings exactly.  Real SVG delivery requires
``target_element_map``; legacy ids/labels are retained for compatibility but cannot
pass without the map. Text/language then come from the real edited SVG DOM and
observed.labels cannot override them. Explicit data-bbox/bbox declarations can
drive box checks only with validated target/parent-text x/y anchors; no rendered
bounds, OCR, or edits are made.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import sys
import tempfile
import xml.etree.ElementTree as ET

SOURCE_KEYS = ("source", "original", "from", "current", "incorrect", "before", "old", "原文", "错误文字")
TARGET_KEYS = ("expected", "target", "to", "corrected", "replacement", "after", "new", "text", "修正后", "目标文字")
ID_KEYS = ("id", "label_id", "key", "name")
COLLECTION_KEYS = {
    "replacements", "replacement_table", "label_replacements", "text_replacements",
    "corrections", "label_map", "labels", "bilingual", "bilingual_labels",
    "translations", "translation_table", "zh_en", "en_zh", "label_plan",
}
TARGET_LANGUAGE_KEYS = {"target_language", "target_languages", "output_language", "output_languages"}
LANGUAGE_ALIASES = {
    "zh": "zh", "zh-cn": "zh", "zh_cn": "zh", "chinese": "zh", "中文": "zh", "中": "zh",
    "en": "en", "en-us": "en", "en_us": "en", "english": "en", "英文": "en", "英语": "en", "英": "en",
}


def read_json(path):
    with open(path, "r", encoding="utf-8-sig") as handle:
        return json.load(handle)


def write_json(path, value):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(value, handle, ensure_ascii=False, indent=2, allow_nan=False)
        handle.write("\n")


def language(value):
    if not isinstance(value, str):
        return None
    token = value.strip().lower()
    if token in (" bilingual", "bilingual", "中英双语", "双语", "zh+en", "en+zh",
                 "chinese and english", "english and chinese", "中文和英文", "英文和中文"):
        return "bilingual"
    return LANGUAGE_ALIASES.get(token)


def languages_from(value):
    if isinstance(value, str):
        lang = language(value)
        return ["zh", "en"] if lang == "bilingual" else ([lang] if lang else [])
    if isinstance(value, list):
        result = []
        for item in value:
            for lang in languages_from(item):
                if lang not in result:
                    result.append(lang)
        return result
    return []


def walk_named(value, names):
    if isinstance(value, dict):
        for key, child in value.items():
            if str(key).lower() in names:
                yield child
            yield from walk_named(child, names)
    elif isinstance(value, list):
        for child in value:
            yield from walk_named(child, names)


def first_value(record, keys):
    for key in keys:
        if key in record and isinstance(record[key], str):
            return record[key]
    lowered = {str(k).lower(): v for k, v in record.items()}
    for key in keys:
        value = lowered.get(key.lower())
        if isinstance(value, str):
            return value
    return None


def bilingual_values(record):
    result = {}
    lowered = {str(k).lower(): v for k, v in record.items()}
    for lang, keys in (("zh", ("zh", "zh_cn", "zh-cn", "chinese", "中文")),
                       ("en", ("en", "en_us", "en-us", "english", "英文"))):
        for key in keys:
            value = lowered.get(key.lower())
            if isinstance(value, str):
                result[lang] = value
                break
    return result


def records_from(collection, target_languages):
    """Copy explicitly supplied label text into canonical records."""
    output = []

    def add(record, fallback_id=None, forced_language=None):
        if isinstance(record, str):
            if len(target_languages) == 1 or forced_language:
                output.append({"id": fallback_id or "label_%03d" % (len(output) + 1),
                               "expected": record,
                               "language": forced_language or target_languages[0]})
            return
        if not isinstance(record, dict):
            return
        base_id = first_value(record, ID_KEYS) or fallback_id or "label_%03d" % (len(output) + 1)
        source = first_value(record, SOURCE_KEYS)
        bilingual = bilingual_values(record)
        if bilingual:
            for lang in target_languages:
                if lang in bilingual:
                    suffix = ":" + lang if len(target_languages) > 1 else ""
                    output.append({"id": base_id + suffix, "source": source,
                                   "expected": bilingual[lang], "language": lang})
            return
        expected = first_value(record, TARGET_KEYS)
        if expected is None:
            return
        lang = language(first_value(record, ("language", "lang", "语言"))) or forced_language
        if lang == "bilingual":
            lang = None
        if lang is None and len(target_languages) == 1:
            lang = target_languages[0]
        output.append({"id": base_id, "source": source, "expected": expected, "language": lang})

    if isinstance(collection, dict):
        bilingual = bilingual_values(collection)
        if bilingual or first_value(collection, TARGET_KEYS) is not None:
            add(collection)
        else:
            for source, target in collection.items():
                if isinstance(target, dict):
                    record = dict(target)
                    record.setdefault("source", source)
                    record.setdefault("id", str(source))
                    add(record)
                elif isinstance(target, str):
                    add({"id": str(source), "source": source, "expected": target})
    elif isinstance(collection, list):
        for index, record in enumerate(collection):
            add(record, "label_%03d" % (index + 1))
    # Keep exact duplicate declarations out, but never deduplicate different text.
    unique = []
    seen = set()
    for record in output:
        marker = (record.get("id"), record.get("expected"), record.get("language"))
        if marker not in seen:
            seen.add(marker)
            unique.append(record)
    return unique


def markdown_tables(text):
    lines = text.splitlines()
    for index in range(len(lines) - 1):
        if "|" not in lines[index] or not re.match(r"^\s*\|?\s*:?-+", lines[index + 1]):
            continue
        def cells(line):
            return [part.strip() for part in line.strip().strip("|").split("|")]
        headers = cells(lines[index])
        rows = []
        cursor = index + 2
        while cursor < len(lines) and "|" in lines[cursor]:
            values = cells(lines[cursor])
            if len(values) == len(headers):
                rows.append(dict(zip(headers, values)))
            cursor += 1
        lower = [h.lower() for h in headers]
        has_target = any(h in TARGET_KEYS or h in ("zh", "zh_cn", "chinese", "中文", "en", "english", "英文") for h in lower)
        zh_headers = {"zh", "zh_cn", "zh-cn", "chinese", "中文"}
        en_headers = {"en", "en_us", "en-us", "english", "英文"}
        has_bilingual_columns = bool(set(lower) & zh_headers) and bool(set(lower) & en_headers)
        has_source = any(h in SOURCE_KEYS for h in lower) or has_bilingual_columns
        if has_target and has_source:
            for row in rows:
                yield row


def json_blocks(text):
    for match in re.finditer(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S | re.I):
        try:
            yield json.loads(match.group(1))
        except json.JSONDecodeError:
            continue


def load_case_materials(value):
    if os.path.isdir(value):
        directory = value
        case_file = os.path.join(directory, "case.json")
        task_file = os.path.join(directory, "task.md")
    else:
        case_file = value
        directory = os.path.dirname(os.path.abspath(value))
        task_file = os.path.join(directory, "task.md")
    case = read_json(case_file) if os.path.isfile(case_file) else {}
    task_text = ""
    if os.path.isfile(task_file):
        with open(task_file, "r", encoding="utf-8-sig") as handle:
            task_text = handle.read()
    # A JSON task supplied directly is also accepted.
    if str(value).lower().endswith(".json") and os.path.basename(value).lower().startswith("task"):
        task_object = read_json(value)
        case = {"task": task_object}
    return case, task_text


def build_plan(case_value):
    case, task_text = load_case_materials(case_value)
    targets = []
    for key in TARGET_LANGUAGE_KEYS:
        for value in walk_named(case, {key}):
            for lang in languages_from(value):
                if lang not in targets:
                    targets.append(lang)
    # A top-level language field is explicit enough; nested per-label fields are not global targets.
    if isinstance(case, dict):
        for lang in languages_from(case.get("language", case.get("languages"))):
            if lang not in targets:
                targets.append(lang)
    for text in (task_text,):
        for match in re.finditer(r"(?:目标语言|输出语言|target language|output language)\s*[:：]\s*([^\n。;；]+)", text, re.I):
            for lang in languages_from(match.group(1).strip()):
                if lang not in targets:
                    targets.append(lang)
        for obj in json_blocks(text):
            for key in TARGET_LANGUAGE_KEYS:
                for value in walk_named(obj, {key}):
                    for lang in languages_from(value):
                        if lang not in targets:
                            targets.append(lang)
    if not targets:
        raise ValueError("target language is not explicitly declared in case/task")

    labels = []
    for collection in walk_named(case, COLLECTION_KEYS):
        labels.extend(records_from(collection, targets))
    for obj in json_blocks(task_text):
        for collection in walk_named(obj, COLLECTION_KEYS):
            labels.extend(records_from(collection, targets))
    for row in markdown_tables(task_text):
        labels.extend(records_from(row, targets))
    unique = []
    seen = set()
    for label in labels:
        marker = (label.get("id"), label.get("expected"), label.get("language"))
        if marker not in seen:
            seen.add(marker)
            unique.append(label)
    labels = unique
    if not labels:
        raise ValueError("no explicit replacement/bilingual label table found; refusing to invent translations")
    for label in labels:
        if not label.get("expected") or label.get("language") not in targets:
            raise ValueError("every planned label needs exact expected text and a requested language: %r" % label)
    case_id = case.get("case_id", case.get("id", "unknown")) if isinstance(case, dict) else "unknown"
    return {
        "schema_version": "1.0", "case_id": str(case_id), "target_languages": targets,
        "labels": labels, "translation_performed": False,
        "comparison": "exact Unicode string equality; digits, symbols, case, subscripts, units and qualifiers are significant",
    }


def layout_check(observed, names):
    containers = [observed]
    for key in ("layout", "layout_checks", "checks"):
        if isinstance(observed.get(key), dict):
            containers.append(observed[key])
    lowered_names = {name.lower() for name in names}
    for container in containers:
        for key, value in container.items():
            if str(key).lower() not in lowered_names:
                continue
            if isinstance(value, bool):
                return {"recorded": True, "pass": value, "measured": value}
            if isinstance(value, list):
                return {"recorded": True, "pass": len(value) == 0, "measured": value}
            if isinstance(value, dict):
                recorded = value.get("checked") is True or "issues" in value or "pass" in value
                issues = value.get("issues")
                passed = value.get("pass")
                if passed is None and isinstance(issues, list):
                    passed = len(issues) == 0
                return {"recorded": recorded, "pass": passed is True, "measured": value}
            return {"recorded": True, "pass": False, "measured": value}
    return {"recorded": False, "pass": False, "measured": None}


def artifact_check(checks, errors, name, passed, measured, note=None):
    checks.append({"name": name, "required": True, "measured": measured,
                   "pass": bool(passed), **({"note": note} if note else {})})
    if not passed:
        errors.append("artifact check failed: %s" % name)


def artifact_file(observed, key, problems):
    value = observed.get(key)
    if not isinstance(value, str) or not value.strip():
        problems.append("%s must be a non-empty path string" % key)
        return None
    path = os.path.abspath(value)
    if not os.path.isfile(path):
        problems.append("%s file does not exist: %s" % (key, value))
        return None
    return path


def bitmap_regions(value, size):
    problems = []
    regions = []
    if not isinstance(value, list) or not value:
        return [], ["target_regions must be a non-empty array of pixel rectangles"]
    for index, record in enumerate(value):
        if not isinstance(record, dict):
            problems.append("target_regions[%d] must be an object" % index)
            continue
        normalized = {}
        for key in ("x", "y", "width", "height"):
            item = record.get(key)
            if isinstance(item, bool) or not isinstance(item, (int, float)) or not math.isfinite(item) or int(item) != item:
                problems.append("target_regions[%d].%s must be a finite integer" % (index, key))
            else:
                normalized[key] = int(item)
        if len(normalized) != 4:
            continue
        x, y, width, height = (normalized[key] for key in ("x", "y", "width", "height"))
        if x < 0 or y < 0 or width <= 0 or height <= 0 or (size and (x + width > size[0] or y + height > size[1])):
            problems.append("target_regions[%d] is empty, negative, or outside the bitmap" % index)
        else:
            regions.append(normalized)
    return regions, problems


def audit_bitmap(observed):
    checks, errors = [], []
    problems = []
    source_path = artifact_file(observed, "source_image", problems)
    edited_path = artifact_file(observed, "edited_image", problems)
    tolerance = observed.get("tolerance", observed.get("bitmap_tolerance", 0))
    if isinstance(tolerance, bool) or not isinstance(tolerance, (int, float)) or not math.isfinite(tolerance) or not 0 <= tolerance <= 64:
        problems.append("tolerance must be a number from 0 through 64; larger values can conceal non-target edits")
        tolerance = 0
    source = edited = None
    size = None
    try:
        from PIL import Image, ImageChops, ImageDraw
    except ImportError as exc:
        artifact_check(checks, errors, "bitmap_inputs", False, {"error": "Pillow is required: %s" % exc})
        artifact_check(checks, errors, "bitmap_non_target_diff", False, {"executed": False})
        return checks, errors, None
    try:
        if source_path:
            source = Image.open(source_path)
            source.load()
        if edited_path:
            edited = Image.open(edited_path)
            edited.load()
    except Exception as exc:
        problems.append("cannot decode bitmap: %s" % exc)
    if source is not None and edited is not None:
        size = edited.size
        if source.size != edited.size:
            problems.append("source_image and edited_image dimensions differ: %r != %r" % (source.size, edited.size))
    elif edited is not None:
        size = edited.size
    elif source is not None:
        size = source.size
    regions, region_problems = bitmap_regions(observed.get("target_regions"), size)
    problems.extend(region_problems)
    measured_inputs = {"source_image": source_path, "edited_image": edited_path,
                       "source_size": source.size if source is not None else None,
                       "edited_size": edited.size if edited is not None else None,
                       "target_regions": regions, "tolerance": tolerance, "errors": problems}
    artifact_check(checks, errors, "bitmap_inputs", not problems, measured_inputs)
    if problems or source is None or edited is None:
        artifact_check(checks, errors, "bitmap_non_target_diff", False, {"executed": False, "errors": problems})
        return checks, errors, size

    source_rgba = source.convert("RGBA")
    edited_rgba = edited.convert("RGBA")
    difference = ImageChops.difference(source_rgba, edited_rgba)
    channels = difference.split()
    maximum = channels[0]
    for channel in channels[1:]:
        maximum = ImageChops.lighter(maximum, channel)
    changed = maximum.point(lambda value: 255 if value > tolerance else 0)
    target_mask = Image.new("L", size, 0)
    draw = ImageDraw.Draw(target_mask)
    for region in regions:
        x, y, width, height = (region[key] for key in ("x", "y", "width", "height"))
        draw.rectangle((x, y, x + width - 1, y + height - 1), fill=255)
    target_pixels = target_mask.histogram()[255]
    outside_pixels = size[0] * size[1] - target_pixels
    if outside_pixels <= 0:
        artifact_check(checks, errors, "bitmap_non_target_diff", False,
                       {"executed": False, "error": "target_regions cover the entire bitmap; no non-target pixels remain to audit",
                        "target_regions": regions, "dimensions": list(size)})
        return checks, errors, size
    outside = Image.new("L", size, 0)
    outside.paste(changed, mask=ImageChops.invert(target_mask))
    changed_outside = outside.histogram()[255]
    ratio = changed_outside / outside_pixels if outside_pixels else 0.0
    measured = {"executed": True, "tolerance": tolerance, "non_target_different_pixels": changed_outside,
                "non_target_pixels": outside_pixels, "non_target_different_ratio": ratio,
                "target_regions": regions, "dimensions": list(size)}
    artifact_check(checks, errors, "bitmap_non_target_diff", changed_outside == 0, measured,
                   "A pixel differs when any RGBA channel differs by more than tolerance; target rectangles are excluded.")
    return checks, errors, size


def svg_local_tag(element):
    return element.tag.rsplit("}", 1)[-1] if isinstance(element.tag, str) else ""


def svg_canvas(root):
    view_box = root.get("viewBox")
    if view_box:
        try:
            values = [float(item) for item in re.split(r"[\s,]+", view_box.strip()) if item]
            if len(values) == 4 and all(math.isfinite(item) for item in values) and values[2] > 0 and values[3] > 0:
                return values
        except ValueError:
            pass
    dimensions = []
    for key in ("width", "height"):
        match = re.fullmatch(r"\s*([+]?(?:\d+(?:\.\d*)?|\.\d+))(?:px)?\s*", root.get(key, ""), re.I)
        if not match:
            return None
        dimensions.append(float(match.group(1)))
    return tuple(dimensions) if all(item > 0 for item in dimensions) else None


def non_target_svg_dom(path, target_ids):
    try:
        root = ET.parse(path).getroot()
    except (ET.ParseError, OSError, UnicodeError) as exc:
        raise ValueError("invalid SVG XML in %s: %s" % (path, exc))
    if svg_local_tag(root) != "svg":
        raise ValueError("XML root must be <svg>: %s" % path)
    canvas = svg_canvas(root)
    indexed = {}
    parents = {child: parent for parent in root.iter() for child in parent}
    for element in root.iter():
        if element.get("id"):
            indexed.setdefault(element.get("id"), []).append(element)
    targets = []
    for target_id in target_ids:
        matches = indexed.get(target_id, [])
        if len(matches) != 1:
            raise ValueError("target element id %r must occur exactly once in %s" % (target_id, path))
        element = matches[0]
        if svg_local_tag(element) not in ("text", "tspan"):
            raise ValueError("target element id %r must be text/tspan, not %s" % (target_id, svg_local_tag(element)))
        targets.append(element)
    target_set = set(targets)
    for element in targets:
        ancestor = parents.get(element)
        while ancestor is not None:
            if ancestor in target_set:
                raise ValueError("nested target_element_ids are ambiguous")
            ancestor = parents.get(ancestor)
    for element in targets:
        parent = parents[element]
        # ElementTree.remove() also drops element.tail. Tail text after a tspan is
        # usually non-target scientific text and must remain part of the DOM diff.
        if element.tail:
            siblings = list(parent)
            position = siblings.index(element)
            if position:
                previous = siblings[position - 1]
                previous.tail = (previous.tail or "") + element.tail
            else:
                parent.text = (parent.text or "") + element.tail
        parent.remove(element)
    # Pretty-printing whitespace is not a graphical DOM change. Non-whitespace
    # text, every remaining attribute, and all graphics remain significant.
    for element in root.iter():
        if element.text is not None and not element.text.strip():
            element.text = None
        if element.tail is not None and not element.tail.strip():
            element.tail = None
    serialized = ET.tostring(root, encoding="unicode")
    canonical = ET.canonicalize(xml_data=serialized, with_comments=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest(), canvas


def svg_inline_style(element):
    declarations = {}
    for item in element.get("style", "").split(";"):
        if ":" in item:
            name, value = item.split(":", 1)
            declarations[name.strip().lower()] = value.strip()
    return declarations


def svg_declaration(element, name):
    """Inline style wins over the same element's presentation attribute."""
    style = svg_inline_style(element)
    return style[name] if name in style else element.get(name)


def inherited_svg_declaration(element, parents, name):
    """Resolve a direct/inherited declaration with inline-style precedence."""
    current = element
    while current is not None:
        declaration = svg_declaration(current, name)
        if declaration is not None:
            return declaration
        current = parents.get(current)
    return None


def svg_text_element_hidden(element, parents):
    """Audit explicit SVG/XML hiding declarations, without claiming rendering."""
    current = element
    while current is not None:
        display = (svg_declaration(current, "display") or "").strip().lower()
        if display == "none" or "hidden" in current.attrib:
            return True
        raw = svg_declaration(current, "opacity")
        if raw is not None:
            try:
                if float(raw) <= 0:
                    return True
            except ValueError:
                pass
        current = parents.get(current)
    # visibility, fill-opacity and font-size are inherited; the nearest direct
    # declaration wins. Ancestor opacity/display:none still hides descendants.
    visibility = (inherited_svg_declaration(element, parents, "visibility") or "").strip().lower()
    if visibility in ("hidden", "collapse"):
        return True
    fill_opacity = inherited_svg_declaration(element, parents, "fill-opacity")
    if fill_opacity is not None:
        try:
            if float(fill_opacity) <= 0:
                return True
        except ValueError:
            pass
    font_size = inherited_svg_declaration(element, parents, "font-size")
    if font_size is not None:
        match = re.fullmatch(r"\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+))(?:px|pt)?\s*", font_size, re.I)
        if match and float(match.group(1)) <= 0:
            return True
    return False


def svg_element_language(element, parents):
    current = element
    while current is not None:
        value = current.get("{http://www.w3.org/XML/1998/namespace}lang", current.get("lang"))
        if isinstance(value, str) and value.strip():
            return value
        current = parents.get(current)
    return None


def resolve_target_elements(observed, expected_ids=None):
    """Resolve legacy ids and the optional plan-label -> edited-element map."""
    problems = []
    has_map = "target_element_map" in observed
    mapping = observed.get("target_element_map") if has_map else None
    map_values = []
    if has_map:
        if not isinstance(mapping, dict) or not mapping:
            problems.append("target_element_map must be a non-empty object of plan label id -> edited text/tspan id")
            mapping = {}
        clean_mapping = {}
        for label_id, element_id in mapping.items():
            if not isinstance(label_id, str) or not label_id or not isinstance(element_id, str) or not element_id:
                problems.append("target_element_map keys and values must be non-empty strings")
                continue
            clean_mapping[label_id] = element_id
            map_values.append(element_id)
        mapping = clean_mapping
        if len(set(map_values)) != len(map_values):
            problems.append("target_element_map element ids must be unique")
        if expected_ids is not None:
            expected_set = set(expected_ids)
            missing_keys = sorted(expected_set - set(mapping))
            extra_keys = sorted(set(mapping) - expected_set)
            if missing_keys or extra_keys or len(mapping) != len(expected_ids):
                problems.append("target_element_map must map every plan label id exactly once; missing=%r extra=%r" %
                                (missing_keys, extra_keys))
        target_ids = [mapping[item] for item in expected_ids if item in mapping] if expected_ids is not None else list(mapping.values())
    else:
        target_ids = observed.get("target_element_ids")
    if (not isinstance(target_ids, list) or not target_ids or
            any(not isinstance(item, str) or not item for item in target_ids) or len(set(target_ids)) != len(target_ids)):
        problems.append("target_element_ids/resolved map values must be a non-empty array of unique, non-empty strings")
        target_ids = []
    if has_map and "target_element_ids" in observed:
        legacy = observed.get("target_element_ids")
        legacy_valid = (isinstance(legacy, list) and legacy and
                        all(isinstance(item, str) and item for item in legacy) and len(set(legacy)) == len(legacy))
        if not legacy_valid or len(legacy) != len(map_values) or set(legacy) != set(map_values):
            problems.append("target_element_ids and target_element_map must contain the same unique edited element ids")
    return target_ids, mapping if has_map else None, problems


def parse_svg_data_bbox(element):
    """Read only an explicit four-number declaration; never estimate a rendered bbox."""
    attribute = "data-bbox" if element.get("data-bbox") is not None else "bbox" if element.get("bbox") is not None else None
    if attribute is None:
        return None, None
    raw = element.get(attribute)
    try:
        values = [float(item) for item in re.split(r"[\s,]+", raw.strip()) if item]
        if len(values) != 4 or not all(math.isfinite(item) for item in values) or values[2] <= 0 or values[3] <= 0:
            raise ValueError("expected x,y,width,height with positive width/height")
    except (ValueError, AttributeError) as exc:
        raise ValueError("%s on id %r is not a parseable x,y,width,height declaration: %s" %
                         (attribute, element.get("id"), exc))
    return {"id": element.get("id"), "x": values[0], "y": values[1],
            "width": values[2], "height": values[3],
            "source": "svg_data_bbox", "bbox_attribute": attribute}, attribute


def explicit_svg_font_size(element, parents):
    raw = inherited_svg_declaration(element, parents, "font-size")
    if raw is None:
        return None
    match = re.fullmatch(r"\s*([+]?(?:\d+(?:\.\d*)?|\.\d+))(?:px|pt)?\s*", raw, re.I)
    return float(match.group(1)) if match else None


def parse_svg_anchor_coordinate(raw, element_id, coordinate):
    """Parse the first explicit user-unit/px x/y value; never infer an anchor."""
    try:
        tokens = [item for item in re.split(r"[\s,]+", raw.strip()) if item]
        if not tokens:
            raise ValueError("empty coordinate")
        # SVG permits coordinate lists. The first value is the initial anchor.
        match = re.fullmatch(
            r"([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)(px)?", tokens[0], re.I)
        if not match:
            raise ValueError("expected a finite number or px user-unit coordinate")
        value = float(match.group(1))
        if not math.isfinite(value):
            raise ValueError("coordinate must be finite")
        return value
    except (ValueError, AttributeError) as exc:
        raise ValueError("target id %r has unparseable %s anchor %r: %s" %
                         (element_id, coordinate, raw, exc))


def svg_text_anchor(element, parents):
    """Read target text/tspan x/y, falling back only to its parent text."""
    sources = [element]
    parent = parents.get(element)
    if parent is not None and svg_local_tag(parent) == "text":
        sources.append(parent)
    element_id = element.get("id")
    record = {"element_id": element_id, "x": None, "y": None,
              "x_source_element_id": None, "y_source_element_id": None}
    errors = []
    for coordinate in ("x", "y"):
        parse_failed = False
        for source in sources:
            raw = source.get(coordinate)
            if raw is None:
                continue
            try:
                record[coordinate] = parse_svg_anchor_coordinate(raw, element_id, coordinate)
                record[coordinate + "_source_element_id"] = source.get("id")
            except ValueError as exc:
                errors.append(str(exc))
                parse_failed = True
            break
        if record[coordinate] is None and not parse_failed:
            errors.append("target id %r needs an explicit %s on the target text/tspan or parent text when data-bbox/bbox is used" %
                          (element_id, coordinate))
    record["source"] = "edited_svg_dom_x_y"
    record["renderer_computed"] = False
    return record, errors


def extract_mapped_svg_labels(observed, expected):
    """Extract plan labels from the real edited DOM; observed.labels is not evidence here."""
    actual = {}
    problems = []
    derived_boxes = None
    expected_ids = [record["id"] for record in expected]
    target_ids, mapping, resolve_problems = resolve_target_elements(observed, expected_ids)
    problems.extend(resolve_problems)
    edited_path = artifact_file(observed, "edited_svg", problems)
    root = None
    if edited_path:
        try:
            root = ET.parse(edited_path).getroot()
            if svg_local_tag(root) != "svg":
                raise ValueError("XML root must be <svg>")
        except (ET.ParseError, OSError, UnicodeError, ValueError) as exc:
            problems.append("cannot parse edited_svg for target_element_map: %s" % exc)
            root = None
    indexed = {}
    parents = {}
    if root is not None:
        parents = {child: parent for parent in root.iter() for child in parent}
        for element in root.iter():
            if element.get("id"):
                indexed.setdefault(element.get("id"), []).append(element)
    elements = {}
    bbox_attributes = {}
    for record in expected:
        label_id = record["id"]
        element_id = mapping.get(label_id) if isinstance(mapping, dict) else None
        if not element_id:
            continue
        matches = indexed.get(element_id, [])
        if len(matches) != 1:
            problems.append("edited target element id %r for plan label %r must occur exactly once" %
                            (element_id, label_id))
            continue
        element = matches[0]
        if svg_local_tag(element) not in ("text", "tspan"):
            problems.append("edited target element id %r must be text/tspan, not %s" %
                            (element_id, svg_local_tag(element)))
            continue
        elements[label_id] = element
        hidden = svg_text_element_hidden(element, parents)
        if hidden:
            problems.append("edited target element id %r is hidden by explicit SVG/XML declarations" % element_id)
        text = "".join(element.itertext())
        actual[label_id] = {"text": text, "language": language(svg_element_language(element, parents)),
                            "element_id": element_id, "visible": not hidden,
                            "font_family": inherited_svg_declaration(element, parents, "font-family")}
        attribute = "data-bbox" if element.get("data-bbox") is not None else "bbox" if element.get("bbox") is not None else None
        if attribute:
            bbox_attributes[label_id] = attribute
    anchor_audit = None
    if root is not None and elements and bbox_attributes:
        if len(bbox_attributes) == len(expected) and len(elements) == len(expected):
            candidate_boxes = []
            boxes_by_label = {}
            anchor_problems = []
            anchors = []
            for record in expected:
                label_id = record["id"]
                try:
                    box, attribute = parse_svg_data_bbox(elements[label_id])
                    boxes_by_label[label_id] = box
                except ValueError as exc:
                    problems.append(str(exc))
                    continue
                font_size = explicit_svg_font_size(elements[label_id], parents)
                if font_size is not None:
                    box["font_size"] = font_size
                candidate_boxes.append(box)
            for record in expected:
                label_id = record["id"]
                element = elements[label_id]
                anchor, errors = svg_text_anchor(element, parents)
                anchor["plan_id"] = label_id
                anchor["inside_declared_bbox"] = None
                anchor_problems.extend(errors)
                box = boxes_by_label.get(label_id)
                if box is not None and anchor["x"] is not None and anchor["y"] is not None:
                    inside = (box["x"] - 1e-9 <= anchor["x"] <= box["x"] + box["width"] + 1e-9 and
                              box["y"] - 1e-9 <= anchor["y"] <= box["y"] + box["height"] + 1e-9)
                    anchor["inside_declared_bbox"] = inside
                    if not inside:
                        anchor_problems.append(
                            "target id %r x/y anchor (%s,%s) is outside its declared %s bbox" %
                            (element.get("id"), anchor["x"], anchor["y"],
                             "data-bbox" if element.get("data-bbox") is not None else "bbox"))
                anchors.append(anchor)
            duplicate_pairs = []
            for left_index, left in enumerate(anchors):
                if left["x"] is None or left["y"] is None:
                    continue
                for right in anchors[left_index + 1:]:
                    if right["x"] is None or right["y"] is None:
                        continue
                    if math.isclose(left["x"], right["x"], rel_tol=0, abs_tol=1e-9) and \
                            math.isclose(left["y"], right["y"], rel_tol=0, abs_tol=1e-9):
                        pair = {"ids": [left["element_id"], right["element_id"]],
                                "x": left["x"], "y": left["y"]}
                        duplicate_pairs.append(pair)
                        anchor_problems.append(
                            "target ids %r and %r share the same x/y anchor (%s,%s); separate data-bbox declarations cannot conceal coincident text anchors" %
                            (left["element_id"], right["element_id"], left["x"], left["y"]))
            if len(candidate_boxes) == len(expected):
                derived_boxes = candidate_boxes
            anchor_audit = {
                "source": "edited_svg_dom_x_y", "renderer_computed": False,
                "anchors": anchors, "duplicate_anchor_pairs": duplicate_pairs,
                "failures": anchor_problems, "pass": not anchor_problems,
                "note": "x/y are explicit SVG DOM anchors from each target text/tspan or its parent text, not renderer-computed glyph bounds.",
            }
            problems.extend(anchor_problems)
        elif "label_boxes" not in observed:
            problems.append("data-bbox/bbox must be present on every mapped target for automatic boxes; otherwise Agent must provide label_boxes")
    measured = {
        "source": "edited_svg_real_dom", "edited_svg": edited_path,
        "target_element_map": mapping, "target_element_ids": target_ids,
        "labels": [{"plan_id": label_id, **value} for label_id, value in actual.items()],
        "derived_label_boxes": derived_boxes,
        "svg_data_bbox_anchor_audit": anchor_audit,
        "agent_label_boxes_superseded": derived_boxes is not None and "label_boxes" in observed,
        "errors": problems,
        "note": "Text, xml:lang/lang, effective font-family and any x/y anchors come from the edited DOM. data-bbox/bbox is an explicit declaration, not a computed rendered bounding box.",
    }
    return actual, derived_boxes, measured, problems


def audit_svg(observed, expected_ids=None):
    checks, errors = [], []
    problems = []
    source_path = artifact_file(observed, "source_svg", problems)
    edited_path = artifact_file(observed, "edited_svg", problems)
    target_ids, mapping, target_problems = resolve_target_elements(observed, expected_ids)
    problems.extend(target_problems)
    canvas = None
    source_hash = edited_hash = None
    if not problems:
        try:
            source_hash, source_canvas = non_target_svg_dom(source_path, target_ids)
            edited_hash, edited_canvas = non_target_svg_dom(edited_path, target_ids)
            canvas = edited_canvas
            if source_canvas != edited_canvas:
                problems.append("source_svg and edited_svg canvas dimensions differ")
        except ValueError as exc:
            problems.append(str(exc))
            try:
                canvas = svg_canvas(ET.parse(edited_path).getroot())
            except Exception:
                canvas = None
    artifact_check(checks, errors, "svg_inputs", not problems,
                   {"source_svg": source_path, "edited_svg": edited_path,
                    "target_element_ids": target_ids, "target_element_map": mapping, "errors": problems})
    dom_pass = not problems and source_hash is not None and source_hash == edited_hash
    artifact_check(checks, errors, "svg_non_target_dom_diff", dom_pass,
                   {"executed": source_hash is not None and edited_hash is not None,
                    "non_target_changed": source_hash is not None and edited_hash is not None and source_hash != edited_hash,
                    "source_non_target_canonical_sha256": source_hash,
                    "edited_non_target_canonical_sha256": edited_hash,
                    "target_element_ids": target_ids, "errors": problems})
    return checks, errors, canvas


def audit_label_boxes(observed, canvas):
    checks, errors = [], []
    if "label_boxes" not in observed:
        return checks, errors
    raw = observed.get("label_boxes")
    problems = []
    boxes = []
    if not isinstance(raw, list) or not raw:
        raw = []
        problems.append("label_boxes must be a non-empty array when supplied")
    derived = (observed.get("_label_boxes_derived_from_svg") is True and bool(raw) and
               all(isinstance(record, dict) and record.get("source") == "svg_data_bbox" for record in raw))
    if canvas is None:
        problems.append("label_boxes require a measurable edited SVG viewBox/width-height or bitmap canvas")
    for index, record in enumerate(raw):
        if not isinstance(record, dict):
            problems.append("label_boxes[%d] must be an object" % index)
            continue
        box = {}
        required_keys = ["id", "x", "y", "width", "height"]
        if not derived or "font_size" in record:
            required_keys.append("font_size")
        for key in required_keys:
            value = record.get(key)
            if key == "id":
                if not isinstance(value, str) or not value:
                    problems.append("label_boxes[%d].id must be non-empty" % index)
                else:
                    box[key] = value
            elif isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                problems.append("label_boxes[%d].%s must be a finite number" % (index, key))
            else:
                box[key] = float(value)
        if derived:
            box["source"] = "svg_data_bbox"
            box["bbox_attribute"] = record.get("bbox_attribute")
        if len([key for key in required_keys if key in box]) == len(required_keys):
            boxes.append(box)
    ids = [box["id"] for box in boxes]
    duplicate_ids = sorted({item for item in ids if ids.count(item) > 1})
    if duplicate_ids:
        problems.append("label_boxes ids must be unique: %s" % duplicate_ids)
    canvas_bounds = None
    if canvas is not None:
        if len(canvas) == 4:
            canvas_bounds = tuple(float(value) for value in canvas)
        elif len(canvas) == 2:
            canvas_bounds = (0.0, 0.0, float(canvas[0]), float(canvas[1]))
        else:
            problems.append("unsupported canvas measurement")
    bounds_failures = []
    for box in boxes:
        if box["width"] <= 0 or box["height"] <= 0:
            bounds_failures.append({"id": box["id"], "reason": "non-positive size"})
        elif canvas_bounds:
            x0, y0, canvas_width, canvas_height = canvas_bounds
            if (box["x"] < x0 - 1e-9 or box["y"] < y0 - 1e-9 or
                    box["x"] + box["width"] > x0 + canvas_width + 1e-9 or
                    box["y"] + box["height"] > y0 + canvas_height + 1e-9):
                bounds_failures.append({"id": box["id"], "reason": "outside canvas", "canvas": list(canvas_bounds)})
    box_measured = {"canvas": list(canvas) if canvas else None,
                    "source": "svg_data_bbox" if derived else "agent",
                    "boxes": boxes, "schema_errors": problems, "failures": bounds_failures}
    artifact_check(checks, errors, "label_box_bounds", not problems and not bounds_failures, box_measured,
                   "svg_data_bbox boxes are explicit SVG declarations, not renderer-computed bounds." if derived else None)
    overlaps = []
    for left_index, left in enumerate(boxes):
        for right in boxes[left_index + 1:]:
            overlap_width = min(left["x"] + left["width"], right["x"] + right["width"]) - max(left["x"], right["x"])
            overlap_height = min(left["y"] + left["height"], right["y"] + right["height"]) - max(left["y"], right["y"])
            if overlap_width > 0 and overlap_height > 0:
                overlaps.append({"ids": [left["id"], right["id"]], "overlap_width": overlap_width, "overlap_height": overlap_height})
    artifact_check(checks, errors, "label_box_overlap", not overlaps,
                   {"source": "svg_data_bbox" if derived else "agent", "overlap_pairs": overlaps})
    minimum = observed.get("min_font_size", 6.0)
    minimum_valid = not isinstance(minimum, bool) and isinstance(minimum, (int, float)) and math.isfinite(minimum) and minimum > 0
    # A bbox has no font-size information.  Only an explicit SVG font-size permits
    # the derived-box font check; never invent a size to make the schema complete.
    if not derived or any("font_size" in box for box in boxes):
        missing_sizes = [box["id"] for box in boxes if "font_size" not in box]
        too_small = [{"id": box["id"], "font_size": box["font_size"]} for box in boxes
                     if "font_size" in box and (box["font_size"] <= 0 or minimum_valid and box["font_size"] < minimum)]
        artifact_check(checks, errors, "label_box_min_font_size", minimum_valid and not too_small and not missing_sizes,
                       {"minimum": minimum, "failures": too_small, "font_size_unavailable": missing_sizes})
    return checks, errors


def audit_real_artifacts(observed, expected_ids=None):
    bitmap_keys = {"source_image", "edited_image", "target_regions"}
    svg_keys = {"source_svg", "edited_svg", "target_element_ids", "target_element_map"}
    has_bitmap = any(key in observed for key in bitmap_keys)
    has_svg = any(key in observed for key in svg_keys)
    checks, errors = [], []
    canvas = None
    if has_bitmap and has_svg:
        artifact_check(checks, errors, "artifact_evidence", False,
                       {"error": "provide exactly one bitmap or SVG artifact pair, not both"})
    elif has_bitmap:
        checks, errors, canvas = audit_bitmap(observed)
    elif has_svg:
        checks, errors, canvas = audit_svg(observed, expected_ids)
    else:
        artifact_check(checks, errors, "artifact_evidence", False,
                       {"error": "real delivery requires source_image/edited_image/target_regions or source_svg/edited_svg/target_element_map; legacy target_element_ids may be retained but cannot replace the map; observation declarations alone are insufficient"})
    box_checks, box_errors = audit_label_boxes(observed, canvas)
    checks.extend(box_checks)
    errors.extend(box_errors)
    return checks, errors


def verify_plan(plan, observed):
    errors = []
    checks = []

    def add(name, passed, measured, note=None):
        checks.append({"name": name, "required": True, "measured": measured,
                       "pass": bool(passed), **({"note": note} if note else {})})

    expected = plan.get("labels", [])
    targets = plan.get("target_languages", [])
    if not isinstance(expected, list) or not expected:
        errors.append("plan.labels must be a non-empty array")
        expected = []
    if not isinstance(targets, list) or not targets or any(item not in ("zh", "en") for item in targets):
        errors.append("plan.target_languages must explicitly contain zh and/or en")
        targets = []
    plan_errors = []
    valid_expected = []
    for index, record in enumerate(expected):
        if not isinstance(record, dict):
            plan_errors.append("plan label %d is not an object" % index)
            continue
        lid = record.get("id")
        wanted_text = record.get("expected")
        wanted_language = record.get("language")
        if not isinstance(lid, str) or not lid.strip():
            plan_errors.append("plan label %d has no non-empty string id" % index)
            continue
        if not isinstance(wanted_text, str) or not wanted_text:
            plan_errors.append("plan label %s has no non-empty expected string" % lid)
            continue
        if wanted_language not in ("zh", "en") or wanted_language not in targets:
            plan_errors.append("plan label %s has invalid/unrequested language %r" % (lid, wanted_language))
            continue
        valid_expected.append(record)
    add("plan_label_schema", not plan_errors and len(valid_expected) == len(expected), plan_errors)
    errors.extend(plan_errors)
    expected_ids = [record.get("id") for record in valid_expected]
    expected_duplicates = sorted({lid for lid in expected_ids if expected_ids.count(lid) > 1})
    expected_by_id = {record["id"]: record for record in valid_expected}
    svg_delivery = any(key in observed for key in
                       ("source_svg", "edited_svg", "target_element_ids", "target_element_map"))
    mapped_mode = "target_element_map" in observed
    effective_observed = observed
    mapped_measured = None
    actual = {}
    duplicates = []
    if mapped_mode:
        actual, derived_boxes, mapped_measured, mapped_problems = extract_mapped_svg_labels(observed, valid_expected)
        if derived_boxes is not None:
            effective_observed = dict(observed)
            effective_observed["label_boxes"] = derived_boxes
            effective_observed["_label_boxes_derived_from_svg"] = True
    else:
        raw_labels = observed.get("labels", observed.get("observed"))
        if isinstance(raw_labels, dict):
            raw_labels = [{"id": key, "text": value} for key, value in raw_labels.items()]
        if not isinstance(raw_labels, list):
            raw_labels = []
            errors.append("observed.labels must be an array or id-to-text object")
        for index, record in enumerate(raw_labels):
            if not isinstance(record, dict):
                errors.append("observed label %d is not an object" % index)
                continue
            lid = record.get("id", record.get("label_id"))
            text = record.get("text", record.get("observed", record.get("value")))
            lang = language(record.get("language", record.get("lang")))
            if not isinstance(lid, str) or not lid:
                errors.append("observed label %d has no id" % index)
                continue
            if lid in actual:
                duplicates.append(lid)
            actual[lid] = {"text": text, "language": lang}
    missing = [lid for lid in expected_by_id if lid not in actual]
    unexpected = [lid for lid in actual if lid not in expected_by_id]
    mismatches = []
    wrong_languages = []
    for lid, wanted in expected_by_id.items():
        if lid not in actual:
            continue
        got = actual[lid]
        # Deliberately no whitespace, Unicode compatibility, number, or case normalization.
        if got["text"] != wanted["expected"]:
            mismatches.append({"id": lid, "expected": wanted["expected"], "observed": got["text"]})
        if got["language"] != wanted["language"]:
            wrong_languages.append({"id": lid, "expected": wanted["language"], "observed": got["language"]})
    extra_recorded = "extra_labels" in observed or "extras" in observed
    declared_extra = observed.get("extra_labels", observed.get("extras", []))
    if not isinstance(declared_extra, list):
        errors.append("extra_labels must be an explicitly recorded array")
        declared_extra = []
    if not extra_recorded:
        errors.append("extra_labels must be explicitly recorded")
    unrequested_recorded = "unrequested_languages" in observed
    declared_unrequested = observed.get("unrequested_languages", [])
    if not isinstance(declared_unrequested, list):
        errors.append("unrequested_languages must be an explicitly recorded array")
        declared_unrequested = []
    if not unrequested_recorded:
        errors.append("unrequested_languages must be explicitly recorded")
    unrequested = wrong_languages + [{"declared": item} for item in declared_unrequested]
    add("missing_labels", not missing, missing)
    add("unexpected_or_extra_labels", not unexpected and not declared_extra and not duplicates and not expected_duplicates and extra_recorded,
        {"unexpected_ids": unexpected, "extra_labels": declared_extra, "duplicate_observed_ids": duplicates,
         "duplicate_plan_ids": expected_duplicates, "explicitly_recorded": extra_recorded})
    add("exact_label_text", not mismatches, mismatches,
        ("Text was extracted from edited_svg real DOM; observed.labels cannot override it. " if mapped_mode else "") +
        "Exact comparison preserves digits, symbols, subscripts, units and scientific qualifiers.")
    add("requested_languages_only", not unrequested and unrequested_recorded,
        {"items": unrequested, "explicitly_recorded": unrequested_recorded,
         "language_source": "edited_svg xml:lang/lang" if mapped_mode else "observed.labels"})
    for canonical, aliases in (
        ("line_breaks", ("line_breaks", "linebreaks", "换行")),
        ("overlap", ("overlap", "overlaps", "重叠")),
        ("occlusion", ("occlusion", "occlusions", "遮挡")),
        ("non_target_changes", ("non_target_changes", "non_target_change", "非目标改变")),
    ):
        result = layout_check(observed, aliases)
        add(canonical, result["recorded"] and result["pass"], result["measured"],
            "Must be explicitly recorded from Agent visual review; pass means no unresolved issue." if not result["recorded"] else None)
    reviewed_output = observed.get("reviewed_output")
    method = observed.get("observation_method")
    add("real_output_visual_review", bool(reviewed_output) and method == "agent_visual_review",
        {"reviewed_output": reviewed_output, "observation_method": method},
        "This is a provenance declaration, not OCR or independent proof of visual truth.")
    artifact_checks, artifact_errors = audit_real_artifacts(effective_observed, expected_ids)
    if svg_delivery:
        artifact_check(artifact_checks, artifact_errors, "svg_target_element_map_required", mapped_mode,
                       {"status": "provided" if mapped_mode else "unverified",
                        "target_element_map_present": mapped_mode,
                        "legacy_target_element_ids_retained": "target_element_ids" in observed,
                        "legacy_observed_labels_retained": "labels" in observed},
                       "Real SVG delivery requires target_element_map. Without it, target_element_ids + observed.labels remain legacy-compatible inputs but label verification is explicitly unverified/failed.")
    if mapped_mode:
        artifact_check(artifact_checks, artifact_errors, "svg_target_text_dom",
                       not mapped_problems and len(actual) == len(expected_by_id), mapped_measured,
                       "Mapped labels must be unique, visible edited-SVG text/tspan elements; hidden/missing/duplicate ids fail.")
        anchor_audit = (mapped_measured or {}).get("svg_data_bbox_anchor_audit")
        if anchor_audit is not None:
            artifact_check(artifact_checks, artifact_errors, "svg_data_bbox_anchors", anchor_audit["pass"], anchor_audit,
                           "Every declared data-bbox/bbox must contain the actual target/parent-text x/y anchor; coincident anchors fail even when declared boxes are separate. No renderer-computed bounds are claimed.")
    errors.extend(artifact_errors)
    errors.extend(["missing labels: %s" % missing] if missing else [])
    errors.extend(["unexpected labels: %s" % unexpected] if unexpected else [])
    errors.extend(["exact text mismatch: %s" % item["id"] for item in mismatches])
    errors.extend(["wrong/unrequested language: %s" % item.get("id", "declared") for item in unrequested])
    errors.extend(["layout/review check failed: %s" % item["name"] for item in checks if not item["pass"] and item["name"] not in {
        "missing_labels", "unexpected_or_extra_labels", "exact_label_text", "requested_languages_only"
    }])
    return {
        "pass": not errors and all(item["pass"] for item in checks),
        "case_id": plan.get("case_id"), "target_languages": targets,
        "label_text_source": ("edited_svg_real_dom" if mapped_mode else
                              "unverified_missing_target_element_map" if svg_delivery else "observed.labels"),
        "derived_label_boxes": (mapped_measured or {}).get("derived_label_boxes") if mapped_mode else None,
        "checks": checks, "artifact_checks": artifact_checks, "errors": errors,
        "note": "Exact-text and Agent-observation audit plus real bitmap/SVG comparisons; real SVG delivery requires target_element_map. With the map, text/language and any svg_data_bbox boxes plus their explicit x/y anchor checks come from the edited DOM. No OCR, translation, rendering, image editing, or rendered-bbox computation was executed. Automated checks do not prove scientific quality.",
    }


def command_plan(args):
    plan = build_plan(args.case)
    write_json(args.out, plan)
    print(json.dumps({"ok": True, "out": args.out, "label_count": len(plan["labels"]),
                      "target_languages": plan["target_languages"], "translation_performed": False}, ensure_ascii=False, indent=2))
    return 0


def command_verify(args):
    try:
        plan = read_json(args.plan)
        observed = read_json(args.observed)
        if not isinstance(plan, dict) or not isinstance(observed, dict):
            raise ValueError("plan and observed roots must be objects")
        audit = verify_plan(plan, observed)
    except Exception as exc:
        audit = {"pass": False, "checks": [{"name": "input", "required": True, "measured": None, "pass": False}],
                 "errors": [str(exc)], "note": "Verification failed before comparison; no OCR was performed."}
    write_json(args.out, audit)
    # Real DOM evidence can contain subscripts and other non-GBK characters;
    # keep stdout portable on Windows while the audit file remains UTF-8.
    print(json.dumps(audit, ensure_ascii=True, indent=2))
    return 0 if audit["pass"] else 1


def _self_test():
    with tempfile.TemporaryDirectory(prefix="labelcheck_selftest_") as tmp:
        case = {
            "case_id": "synthetic-label", "target_language": "en",
            "replacements": [
                {"id": "title", "from": "Control", "to": "Control (n = 3)"},
                {"id": "axis", "from": "bad", "to": "H₂O at 25 °C"},
            ],
        }
        case_file = os.path.join(tmp, "case.json")
        write_json(case_file, case)
        plan = build_plan(case_file)
        assert [item["expected"] for item in plan["labels"]] == ["Control (n = 3)", "H₂O at 25 °C"]
        source_svg = os.path.join(tmp, "source.svg")
        edited_svg = os.path.join(tmp, "real-output.svg")
        with open(source_svg, "w", encoding="utf-8") as handle:
            handle.write("<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 200 100'><path id='curve' d='M0 0L1 1'/><text id='title'>Control</text><text id='axis'>bad</text></svg>")
        clean_svg = "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 200 100'><path id='curve' d='M0 0L1 1'/><text id='title' xml:lang='en' x='10' y='10' font-size='10' data-bbox='5,5,90,15'>Control (n = 3)</text><text id='axis' xml:lang='en' x='110' y='65' font-size='10' data-bbox='105,60,80,15'>H₂O at 25 °C</text></svg>"

        def write_edited(content):
            with open(edited_svg, "w", encoding="utf-8") as handle:
                handle.write(content)

        write_edited(clean_svg)
        clean_layout = {name: {"checked": True, "issues": []} for name in
                        ("line_breaks", "overlap", "occlusion", "non_target_changes")}
        observed = {
            "reviewed_output": edited_svg, "observation_method": "agent_visual_review",
            "source_svg": source_svg, "edited_svg": edited_svg,
            "target_element_map": {"title": "title", "axis": "axis"},
            "target_element_ids": ["title", "axis"],
            "labels": [{"id": item["id"], "text": item["expected"], "language": "en"} for item in plan["labels"]],
            "extra_labels": [], "unrequested_languages": [], "layout": clean_layout,
        }
        assert verify_plan(plan, observed)["pass"]
        mapped = json.loads(json.dumps(observed))
        del mapped["target_element_ids"]
        del mapped["labels"]  # Real DOM text/language, not observation declarations, drive map mode.
        mapped_report = verify_plan(plan, mapped)
        assert mapped_report["pass"], mapped_report
        assert all(box["source"] == "svg_data_bbox" for box in mapped_report["derived_label_boxes"])
        anchor_check = next(check for check in mapped_report["artifact_checks"]
                            if check["name"] == "svg_data_bbox_anchors")
        assert anchor_check["pass"] and anchor_check["measured"]["renderer_computed"] is False

        failures = 0
        legacy = json.loads(json.dumps(observed))
        del legacy["target_element_map"]
        legacy_report = verify_plan(plan, legacy)
        assert not legacy_report["pass"]
        assert legacy_report["label_text_source"] == "unverified_missing_target_element_map"
        assert not next(check for check in legacy_report["artifact_checks"]
                        if check["name"] == "svg_target_element_map_required")["pass"]
        failures += 1

        def reject_svg(content, check_name=None):
            nonlocal failures
            write_edited(content)
            report = verify_plan(plan, observed)
            assert not report["pass"], report
            if check_name:
                assert not next(check for check in report["artifact_checks"]
                                if check["name"] == check_name)["pass"], report
            failures += 1
            return report

        reject_svg(clean_svg.replace("Control (n = 3)", "Control (n=3)"), None)
        changed = json.loads(json.dumps(observed)); changed["target_element_map"].pop("axis")
        assert not verify_plan(plan, changed)["pass"]; failures += 1
        write_edited(clean_svg.replace("id='title' xml:lang='en'", "id='title' xml:lang='zh'"))
        assert not verify_plan(plan, observed)["pass"]; failures += 1
        write_edited(clean_svg)
        changed = json.loads(json.dumps(observed)); changed["extra_labels"] = ["unrequested"]
        assert not verify_plan(plan, changed)["pass"]; failures += 1
        changed = json.loads(json.dumps(observed)); del changed["layout"]["overlap"]
        assert not verify_plan(plan, changed)["pass"]; failures += 1
        changed = json.loads(json.dumps(observed)); changed["layout"]["non_target_changes"] = {"checked": True, "issues": ["arrow moved"]}
        assert not verify_plan(plan, changed)["pass"]; failures += 1

        inline_visible = clean_svg.replace(
            "id='title' xml:lang='en' x='10' y='10' font-size='10'",
            "id='title' xml:lang='en' x='10' y='10' display='none' visibility='hidden' opacity='0' font-size='0' font-family='Wrong' style='display:inline;visibility:visible;opacity:1;font-size:10;font-family:DejaVu Sans'")
        write_edited(inline_visible)
        inline_report = verify_plan(plan, observed)
        assert inline_report["pass"], inline_report
        inline_label = next(check for check in inline_report["artifact_checks"]
                            if check["name"] == "svg_target_text_dom")["measured"]["labels"][0]
        assert inline_label["font_family"] == "DejaVu Sans"
        reject_svg(clean_svg.replace("font-size='10' data-bbox='5,5,90,15'",
                                    "font-size='10' display='inline' style='display:none' data-bbox='5,5,90,15'"),
                   "svg_target_text_dom")
        reject_svg(clean_svg.replace("x='10' y='10'", "x='180' y='10'"), "svg_data_bbox_anchors")
        reject_svg(clean_svg.replace("x='10' y='10' ", ""), "svg_data_bbox_anchors")
        duplicate = reject_svg(clean_svg.replace("x='110' y='65'", "x='10' y='10'"),
                               "svg_data_bbox_anchors")
        duplicate_check = next(check for check in duplicate["artifact_checks"]
                               if check["name"] == "svg_data_bbox_anchors")
        assert duplicate_check["measured"]["duplicate_anchor_pairs"]
        reject_svg(clean_svg.replace("x='10' y='10'", "x='bad' y='10'"), "svg_data_bbox_anchors")
        write_edited(clean_svg)
        print(json.dumps({"ok": True, "exact_comparison": True, "failing_cases_detected": failures,
                          "target_element_map_required": True, "target_element_map_dom": True,
                          "inline_style_precedence": True, "svg_data_bbox_boxes": True,
                          "svg_data_bbox_anchors": True, "renderer_bbox_computed": False,
                          "translation_performed": False, "ocr_performed": False}, ensure_ascii=False, indent=2))
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="Literal scientific label planning and Agent-observation audit (no OCR/translation)")
    sub = parser.add_subparsers(dest="command")
    plan = sub.add_parser("plan")
    plan.add_argument("--case", required=True, help="case.json, task JSON, or input directory")
    plan.add_argument("--out", required=True)
    verify = sub.add_parser("verify")
    verify.add_argument("--plan", required=True)
    verify.add_argument("--observed", required=True)
    verify.add_argument("--out", required=True, help="label_audit.json path")
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.self_test:
            return _self_test()
        if args.command == "plan":
            return command_plan(args)
        if args.command == "verify":
            return command_verify(args)
        parser.error("use plan, verify, or --self-test")
    except Exception as exc:
        print(json.dumps({"ok": False, "error": str(exc), "translation_performed": False}, ensure_ascii=False, indent=2))
        return 2


if __name__ == "__main__":
    sys.exit(main())
