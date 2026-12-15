"""Pure-stdlib parsers, serializers, and format detectors for 7 structured formats."""

from __future__ import annotations

import configparser
import csv
import io
import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from fileconv_mcp.models import (
    FORMAT_ALIASES,
    DataFormat,
    Dataset,
    ParseError,
    UnsupportedFormatError,
)

_MD_SEP_CELL_RE = re.compile(r"^:?-{3,}:?$")
_XML_DANGEROUS_RE = re.compile(r"<!\s*(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)
_XML_NAME_START_RE = re.compile(r"^[A-Za-z_]")
_XML_NAME_INVALID_RE = re.compile(r"[^A-Za-z0-9_.-]")
_INI_SECTION_HEADER_RE = re.compile(r"^\s*\[[^\[\]\r\n]+\]\s*$")


def detect_format(
    path: str | Path | None = None,
    text: str | None = None,
) -> DataFormat:
    """Detect structured data format from file extension or content heuristics."""
    if path is not None:
        ext = Path(path).suffix.lower().lstrip(".")
        if ext in FORMAT_ALIASES:
            return FORMAT_ALIASES[ext]

    if text is not None:
        stripped = text.strip()
        if not stripped:
            raise UnsupportedFormatError(
                "Cannot detect format from empty content without a recognized file extension."
            )
        if stripped.startswith("<"):
            return DataFormat.XML
        if stripped.startswith("["):
            try:
                parsed = json.loads(stripped)
                if isinstance(parsed, list):
                    return DataFormat.JSON
            except json.JSONDecodeError:
                pass
            first_line = stripped.splitlines()[0]
            if _INI_SECTION_HEADER_RE.match(first_line):
                return DataFormat.INI
        if stripped.startswith("{"):
            lines = [line.strip() for line in stripped.splitlines() if line.strip()]
            if len(lines) > 1 and all(
                line.startswith("{") and line.endswith("}") for line in lines
            ):
                try:
                    for line in lines[:5]:
                        json.loads(line)
                    return DataFormat.JSONL
                except json.JSONDecodeError:
                    pass
            try:
                json.loads(stripped)
                return DataFormat.JSON
            except json.JSONDecodeError:
                pass
        if _looks_like_markdown_table(stripped):
            return DataFormat.MARKDOWN

        first_line = stripped.splitlines()[0]
        if "\t" in first_line and first_line.count("\t") >= first_line.count(","):
            return DataFormat.TSV
        if "," in first_line:
            return DataFormat.CSV

    raise UnsupportedFormatError(
        "Unable to determine data format. Specify --from / source_format explicitly."
    )


def _deduplicate_headers(raw_headers: list[str], warnings: list[str]) -> list[str]:
    seen: dict[str, int] = {}
    result: list[str] = []
    for idx, raw in enumerate(raw_headers, start=1):
        name = raw.strip()
        if not name:
            name = f"column_{idx}"
            warnings.append(f"Empty header at position {idx} renamed to '{name}'.")
        if name in seen:
            seen[name] += 1
            unique_name = f"{name}_{seen[name]}"
            warnings.append(f"Duplicate header '{name}' renamed to '{unique_name}'.")
            result.append(unique_name)
        else:
            seen[name] = 1
            result.append(name)
    return result


def _stringify_cell(value: Any, *, none_repr: str = "") -> str:
    if value is None:
        return none_repr
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    return str(value)


def _collect_columns(records: list[dict[str, Any]]) -> list[str]:
    columns: list[str] = []
    seen: set[str] = set()
    for record in records:
        for key in record:
            key_str = str(key)
            if key_str not in seen:
                seen.add(key_str)
                columns.append(key_str)
    return columns


# ---------------------------------------------------------------------------
# CSV / TSV
# ---------------------------------------------------------------------------


def parse_delimited(
    text: str,
    *,
    fmt: DataFormat,
    delimiter: str | None = None,
) -> tuple[Dataset, list[str]]:
    """Parse CSV or TSV text into a Dataset."""
    warnings: list[str] = []
    delim = delimiter if delimiter is not None else ("\t" if fmt == DataFormat.TSV else ",")
    if len(delim) != 1:
        raise ParseError(f"Delimiter must be a single character, got {delim!r}.")

    if not text.strip():
        return Dataset(columns=[], rows=[], source_format=fmt), warnings

    reader = csv.reader(io.StringIO(text), delimiter=delim)
    raw_rows = list(reader)
    if not raw_rows:
        return Dataset(columns=[], rows=[], source_format=fmt), warnings

    columns = _deduplicate_headers(raw_rows[0], warnings)
    rows: list[dict[str, Any]] = []
    extra_cols_added = 0

    for row_idx, raw_row in enumerate(raw_rows[1:], start=2):
        if not raw_row or (len(raw_row) == 1 and raw_row[0] == "" and len(columns) > 1):
            continue
        if len(raw_row) > len(columns):
            needed = len(raw_row) - len(columns)
            for _ in range(needed):
                extra_cols_added += 1
                col_name = f"extra_{extra_cols_added}"
                while col_name in columns:
                    extra_cols_added += 1
                    col_name = f"extra_{extra_cols_added}"
                columns.append(col_name)
                for prev in rows:
                    prev[col_name] = ""
            warnings.append(
                f"Row {row_idx} had {len(raw_row)} cells (more than header); added extra columns."
            )

        record: dict[str, Any] = {}
        for col_idx, col_name in enumerate(columns):
            record[col_name] = raw_row[col_idx] if col_idx < len(raw_row) else ""
        rows.append(record)

    return Dataset(columns=columns, rows=rows, source_format=fmt), warnings


def serialize_delimited(
    dataset: Dataset,
    *,
    fmt: DataFormat,
    delimiter: str | None = None,
) -> tuple[str, list[str]]:
    """Serialize a Dataset to CSV or TSV."""
    warnings: list[str] = []
    delim = delimiter if delimiter is not None else ("\t" if fmt == DataFormat.TSV else ",")
    if len(delim) != 1:
        raise ParseError(f"Delimiter must be a single character, got {delim!r}.")

    buf = io.StringIO()
    if not dataset.columns:
        return "", warnings

    writer = csv.writer(buf, delimiter=delim, lineterminator="\n")
    writer.writerow(dataset.columns)
    has_nested = False
    for row in dataset.rows:
        out_row: list[str] = []
        for col in dataset.columns:
            val = row.get(col)
            if isinstance(val, (dict, list)):
                has_nested = True
            out_row.append(_stringify_cell(val))
        writer.writerow(out_row)

    if has_nested:
        warnings.append(
            f"Nested dict/list values were serialized as compact JSON strings for {fmt.value}."
        )
    return buf.getvalue(), warnings


# ---------------------------------------------------------------------------
# JSON
# ---------------------------------------------------------------------------


def parse_json(text: str) -> tuple[Dataset, list[str]]:
    """Parse JSON text (array of objects, single object, or wrapped record list)."""
    warnings: list[str] = []
    if not text.strip():
        raise ParseError("JSON input is empty.")

    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ParseError(
            f"Invalid JSON at line {exc.lineno}, column {exc.colno}: {exc.msg}"
        ) from exc

    records: list[dict[str, Any]] = []
    metadata: dict[str, Any] = {}

    if isinstance(parsed, list):
        if all(isinstance(item, dict) for item in parsed):
            records = [{str(k): v for k, v in item.items()} for item in parsed]
        else:
            records = [{"value": item} for item in parsed]
            warnings.append(
                "JSON array contained non-object elements; wrapped under 'value' column."
            )
    elif isinstance(parsed, dict):
        list_keys = [
            key
            for key, val in parsed.items()
            if isinstance(val, list) and all(isinstance(el, dict) for el in val)
        ]
        if len(parsed) == 1 and len(list_keys) == 1:
            root_key = list_keys[0]
            metadata["json_root_key"] = root_key
            records = [{str(k): v for k, v in item.items()} for item in parsed[root_key]]
            warnings.append(f"Extracted record list from top-level JSON key '{root_key}'.")
        else:
            records = [{str(k): v for k, v in parsed.items()}]
            metadata["single_object"] = True
    else:
        raise ParseError(f"Expected JSON array or object, got {type(parsed).__name__}.")

    columns = _collect_columns(records)
    normalized_rows = [{col: rec.get(col, None) for col in columns} for rec in records]
    return (
        Dataset(
            columns=columns, rows=normalized_rows, source_format=DataFormat.JSON, metadata=metadata
        ),
        warnings,
    )


def serialize_json(dataset: Dataset) -> tuple[str, list[str]]:
    """Serialize a Dataset as a formatted JSON array of objects."""
    rows = [{col: row.get(col, None) for col in dataset.columns} for row in dataset.rows]
    return json.dumps(rows, indent=2, ensure_ascii=False) + "\n", []


# ---------------------------------------------------------------------------
# JSONL (NDJSON)
# ---------------------------------------------------------------------------


def parse_jsonl(text: str) -> tuple[Dataset, list[str]]:
    """Parse newline-delimited JSON objects."""
    warnings: list[str] = []
    records: list[dict[str, Any]] = []
    wrapped_primitives = False

    for line_no, raw_line in enumerate(text.splitlines(), start=1):
        stripped = raw_line.strip()
        if not stripped:
            continue
        try:
            item = json.loads(stripped)
        except json.JSONDecodeError as exc:
            raise ParseError(f"Invalid JSONL at line {line_no}: {exc.msg}") from exc
        if isinstance(item, dict):
            records.append({str(k): v for k, v in item.items()})
        else:
            wrapped_primitives = True
            records.append({"value": item})

    if wrapped_primitives:
        warnings.append("Non-object JSONL lines were wrapped under the 'value' column.")

    columns = _collect_columns(records)
    normalized_rows = [{col: rec.get(col, None) for col in columns} for rec in records]
    return Dataset(columns=columns, rows=normalized_rows, source_format=DataFormat.JSONL), warnings


def serialize_jsonl(dataset: Dataset) -> tuple[str, list[str]]:
    """Serialize a Dataset to newline-delimited JSON."""
    if not dataset.rows:
        return "", []
    lines = [
        json.dumps(
            {col: row.get(col, None) for col in dataset.columns},
            ensure_ascii=False,
            separators=(",", ":"),
        )
        for row in dataset.rows
    ]
    return "\n".join(lines) + "\n", []


# ---------------------------------------------------------------------------
# Markdown Pipe Tables
# ---------------------------------------------------------------------------


def _split_markdown_row(line: str) -> list[str]:
    """Split a GFM table row into unescaped cell strings."""
    stripped = line.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|") and not stripped.endswith(r"\|"):
        stripped = stripped[:-1]

    cells: list[str] = []
    current: list[str] = []
    escaped = False
    for ch in stripped:
        if escaped:
            if ch == "|":
                current.append("|")
            else:
                current.append("\\")
                current.append(ch)
            escaped = False
        elif ch == "\\":
            escaped = True
        elif ch == "|":
            cells.append("".join(current).strip().replace("<br>", "\n"))
            current = []
        else:
            current.append(ch)
    if escaped:
        current.append("\\")
    cells.append("".join(current).strip().replace("<br>", "\n"))
    return cells


def _is_markdown_separator(line: str) -> bool:
    if "|" not in line:
        return False
    cells = _split_markdown_row(line)
    if not cells:
        return False
    return all(bool(_MD_SEP_CELL_RE.match(cell.replace(" ", ""))) for cell in cells)


def _looks_like_markdown_table(text: str) -> bool:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    for idx in range(len(lines) - 1):
        if "|" in lines[idx] and _is_markdown_separator(lines[idx + 1]):
            return True
    return False


def parse_markdown(text: str) -> tuple[Dataset, list[str]]:
    """Parse the first GitHub Flavored Markdown pipe table in text."""
    warnings: list[str] = []
    lines = text.splitlines()

    header_idx: int | None = None
    for idx in range(len(lines) - 1):
        if "|" in lines[idx] and _is_markdown_separator(lines[idx + 1]):
            header_idx = idx
            break

    if header_idx is None:
        raise ParseError("No valid Markdown pipe table found in input.")

    raw_headers = _split_markdown_row(lines[header_idx])
    columns = _deduplicate_headers(raw_headers, warnings)
    rows: list[dict[str, Any]] = []

    for line in lines[header_idx + 2 :]:
        stripped = line.strip()
        if not stripped or "|" not in stripped:
            break
        cells = _split_markdown_row(stripped)
        record = {col: cells[i] if i < len(cells) else "" for i, col in enumerate(columns)}
        rows.append(record)

    return Dataset(columns=columns, rows=rows, source_format=DataFormat.MARKDOWN), warnings


def _escape_markdown_cell(text: str) -> str:
    return text.replace("|", r"\|").replace("\n", "<br>")


def serialize_markdown(dataset: Dataset) -> tuple[str, list[str]]:
    """Serialize a Dataset as an aligned GitHub Flavored Markdown pipe table."""
    warnings: list[str] = []
    if not dataset.columns:
        return "", warnings

    headers = [_escape_markdown_cell(col) for col in dataset.columns]
    matrix: list[list[str]] = []
    has_nested = False

    for row in dataset.rows:
        out_row: list[str] = []
        for col in dataset.columns:
            val = row.get(col)
            if isinstance(val, (dict, list)):
                has_nested = True
            out_row.append(_escape_markdown_cell(_stringify_cell(val)))
        matrix.append(out_row)

    widths = [max(3, len(h)) for h in headers]
    for row_cells in matrix:
        for i, cell in enumerate(row_cells):
            if len(cell) > widths[i]:
                widths[i] = len(cell)

    def fmt_row(cells: list[str]) -> str:
        padded = [cell.ljust(widths[i]) for i, cell in enumerate(cells)]
        return "| " + " | ".join(padded) + " |"

    lines = [
        fmt_row(headers),
        "| " + " | ".join("-" * w for w in widths) + " |",
    ]
    lines.extend(fmt_row(row_cells) for row_cells in matrix)

    if has_nested:
        warnings.append(
            "Nested dict/list values were serialized as compact JSON strings for markdown."
        )
    return "\n".join(lines) + "\n", warnings


# ---------------------------------------------------------------------------
# INI
# ---------------------------------------------------------------------------


def parse_ini(text: str) -> tuple[Dataset, list[str]]:
    """Parse sectioned INI content where each section maps to one record."""
    warnings: list[str] = []
    if not text.strip():
        return Dataset(columns=[], rows=[], source_format=DataFormat.INI), warnings

    parser = configparser.RawConfigParser(allow_no_value=True, strict=False)
    parser.optionxform = str  # type: ignore[assignment]
    try:
        parser.read_string(text)
    except configparser.Error as exc:
        raise ParseError(f"Invalid INI syntax: {exc}") from exc

    records: list[dict[str, Any]] = []
    sections = parser.sections()

    if not sections and parser.defaults():
        rec: dict[str, Any] = {"_section": "DEFAULT"}
        for key, val in parser.defaults().items():
            rec[key] = "" if val is None else val
        records.append(rec)
    else:
        for sec in sections:
            rec = {"_section": sec}
            for key, val in parser.items(sec, raw=True):
                rec[key] = "" if val is None else val
            records.append(rec)

    columns = _collect_columns(records)
    normalized_rows = [{col: rec.get(col, "") for col in columns} for rec in records]
    return Dataset(columns=columns, rows=normalized_rows, source_format=DataFormat.INI), warnings


def serialize_ini(dataset: Dataset) -> tuple[str, list[str]]:
    """Serialize a Dataset as sectioned INI configuration."""
    warnings: list[str] = []
    if not dataset.rows:
        return "", warnings

    has_section_col = "_section" in dataset.columns
    value_cols = [col for col in dataset.columns if col != "_section"]
    used_sections: set[str] = set()
    synthetic_used = False
    multiline_escaped = False
    blocks: list[str] = []

    for idx, row in enumerate(dataset.rows, start=1):
        raw_sec = str(row.get("_section", "")).strip() if has_section_col else ""
        if not raw_sec or "]" in raw_sec or "\n" in raw_sec:
            sec_name = f"row_{idx}"
            synthetic_used = True
        else:
            sec_name = raw_sec

        base_sec = sec_name
        suffix = 2
        while sec_name in used_sections:
            sec_name = f"{base_sec}_{suffix}"
            suffix += 1
            warnings.append(f"Duplicate INI section '{base_sec}' renamed to '{sec_name}'.")
        used_sections.add(sec_name)

        lines = [f"[{sec_name}]"]
        for col in value_cols:
            key = col.replace("=", "_").replace(":", "_").replace("\n", " ").strip() or "key"
            val_str = _stringify_cell(row.get(col))
            if "\n" in val_str:
                multiline_escaped = True
                val_str = val_str.replace("\n", "\\n")
            lines.append(f"{key} = {val_str}")
        blocks.append("\n".join(lines))

    if synthetic_used:
        warnings.append("Generated synthetic INI section headers (row_1..row_N).")
    if multiline_escaped:
        warnings.append("Multiline values were escaped as literal '\\n' in INI output.")

    return "\n\n".join(blocks) + "\n", warnings


# ---------------------------------------------------------------------------
# Flat XML
# ---------------------------------------------------------------------------


def _strip_xml_namespace(tag: str) -> str:
    if tag.startswith("{") and "}" in tag:
        return tag.split("}", 1)[1]
    return tag


def _sanitize_xml_tag(name: str, used: set[str], warnings: list[str]) -> str:
    sanitized = _XML_NAME_INVALID_RE.sub("_", name.strip())
    if not sanitized or not _XML_NAME_START_RE.match(sanitized):
        sanitized = f"f_{sanitized}" if sanitized else "field"
    if sanitized.lower().startswith("xml"):
        sanitized = f"f_{sanitized}"

    candidate = sanitized
    counter = 2
    while candidate in used:
        candidate = f"{sanitized}_{counter}"
        counter += 1
    used.add(candidate)

    if candidate != name:
        warnings.append(f"Column '{name}' sanitized to XML tag '<{candidate}>'.")
    return candidate


def parse_xml(text: str) -> tuple[Dataset, list[str]]:
    """Parse flat record-oriented XML into a Dataset."""
    warnings: list[str] = []
    if not text.strip():
        raise ParseError("XML input is empty.")
    if _XML_DANGEROUS_RE.search(text):
        raise ParseError("XML DOCTYPE and ENTITY declarations are rejected for security.")

    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise ParseError(f"Invalid XML: {exc}") from exc

    children = list(root)
    records: list[dict[str, Any]] = []

    if not children:
        if root.attrib:
            records.append({f"@{k}": v for k, v in root.attrib.items()})
    else:
        # Check if children are record containers (have sub-elements or attributes)
        # or if root itself represents a single flat record of leaf elements.
        children_have_structure = any(
            len(list(child)) > 0 or bool(child.attrib) for child in children
        )
        unique_child_tags = {_strip_xml_namespace(child.tag) for child in children}

        if children_have_structure or len(unique_child_tags) == 1:
            for child in children:
                rec: dict[str, Any] = {}
                for attr_k, attr_v in child.attrib.items():
                    rec[f"@{_strip_xml_namespace(attr_k)}"] = attr_v
                sub_elements = list(child)
                if sub_elements:
                    for sub in sub_elements:
                        tag = _strip_xml_namespace(sub.tag)
                        if sub.attrib.get("null") == "true" and not (sub.text or ""):
                            val: Any = None
                        elif len(list(sub)) > 0:
                            val = ET.tostring(sub, encoding="unicode")
                            warnings.append(
                                f"Nested XML element '<{tag}>' preserved as raw XML string."
                            )
                        else:
                            val = sub.text if sub.text is not None else ""
                        if tag in rec:
                            existing = rec[tag]
                            if isinstance(existing, list):
                                existing.append(val)
                            else:
                                rec[tag] = [existing, val]
                        else:
                            rec[tag] = val
                elif not child.attrib:
                    tag = _strip_xml_namespace(child.tag)
                    rec[tag] = child.text if child.text is not None else ""
                records.append(rec)
        else:
            rec = {}
            for child in children:
                tag = _strip_xml_namespace(child.tag)
                if child.attrib.get("null") == "true" and not (child.text or ""):
                    rec[tag] = None
                else:
                    rec[tag] = child.text if child.text is not None else ""
            records.append(rec)

    columns = _collect_columns(records)
    normalized_rows = [{col: rec.get(col, None) for col in columns} for rec in records]
    return Dataset(columns=columns, rows=normalized_rows, source_format=DataFormat.XML), warnings


def serialize_xml(
    dataset: Dataset,
    *,
    root_tag: str = "records",
    row_tag: str = "record",
) -> tuple[str, list[str]]:
    """Serialize a Dataset to indented UTF-8 flat XML."""
    warnings: list[str] = []
    root = ET.Element(root_tag)

    attr_cols: list[tuple[str, str]] = []
    elem_cols: list[tuple[str, str]] = []
    used_tags: set[str] = set()
    used_attrs: set[str] = set()

    for col in dataset.columns:
        if col.startswith("@") and len(col) > 1:
            attr_name = _sanitize_xml_tag(col[1:], used_attrs, warnings)
            attr_cols.append((col, attr_name))
        else:
            tag_name = _sanitize_xml_tag(col, used_tags, warnings)
            elem_cols.append((col, tag_name))

    for row in dataset.rows:
        rec_el = ET.SubElement(root, row_tag)
        for col, attr_name in attr_cols:
            val = row.get(col)
            if val is not None:
                rec_el.set(attr_name, _stringify_cell(val))
        for col, tag_name in elem_cols:
            field_el = ET.SubElement(rec_el, tag_name)
            val = row.get(col)
            if val is None:
                field_el.set("null", "true")
            else:
                field_el.text = _stringify_cell(val)

    ET.indent(root, space="  ")
    xml_body = ET.tostring(root, encoding="unicode")
    return f'<?xml version="1.0" encoding="utf-8"?>\n{xml_body}\n', warnings


# ---------------------------------------------------------------------------
# Unified Dispatch
# ---------------------------------------------------------------------------


def parse_text(
    text: str,
    fmt: DataFormat,
    *,
    delimiter: str | None = None,
) -> tuple[Dataset, list[str]]:
    """Parse normalized text into a Dataset according to fmt."""
    if fmt in (DataFormat.CSV, DataFormat.TSV):
        return parse_delimited(text, fmt=fmt, delimiter=delimiter)
    if fmt == DataFormat.JSON:
        return parse_json(text)
    if fmt == DataFormat.JSONL:
        return parse_jsonl(text)
    if fmt == DataFormat.MARKDOWN:
        return parse_markdown(text)
    if fmt == DataFormat.INI:
        return parse_ini(text)
    if fmt == DataFormat.XML:
        return parse_xml(text)
    raise UnsupportedFormatError(f"Unsupported format: {fmt}")


def serialize_dataset(
    dataset: Dataset,
    fmt: DataFormat,
    *,
    delimiter: str | None = None,
) -> tuple[str, list[str]]:
    """Serialize a Dataset into normalized LF text according to fmt."""
    if fmt in (DataFormat.CSV, DataFormat.TSV):
        return serialize_delimited(dataset, fmt=fmt, delimiter=delimiter)
    if fmt == DataFormat.JSON:
        return serialize_json(dataset)
    if fmt == DataFormat.JSONL:
        return serialize_jsonl(dataset)
    if fmt == DataFormat.MARKDOWN:
        return serialize_markdown(dataset)
    if fmt == DataFormat.INI:
        return serialize_ini(dataset)
    if fmt == DataFormat.XML:
        return serialize_xml(dataset)
    raise UnsupportedFormatError(f"Unsupported format: {fmt}")
