"""Tests for format parsers, serializers, encoding normalization, and schema sniffing."""

from __future__ import annotations

import codecs
import json
from pathlib import Path

import pytest

from fileconv_mcp.encoding import detect_and_decode, encode_text
from fileconv_mcp.engine import ConverterEngine
from fileconv_mcp.formats import detect_format, parse_text, serialize_dataset
from fileconv_mcp.models import DataFormat, ParseError, UnsupportedFormatError
from fileconv_mcp.sandbox import PathSandbox
from fileconv_mcp.schema import coerce_dataset_types, infer_dataset_schema


def test_encoding_bom_and_line_endings() -> None:
    raw = codecs.BOM_UTF8 + b"id,name\r\n1,Alice\r\n2,Bob\r\n"
    decoded = detect_and_decode(raw)
    assert decoded.encoding == "utf-8"
    assert decoded.had_bom is True
    assert decoded.line_ending == "crlf"
    assert decoded.text == "id,name\n1,Alice\n2,Bob\n"

    utf16_raw = codecs.BOM_UTF16_LE + "a,b\r1,2".encode("utf-16-le")
    decoded_16 = detect_and_decode(utf16_raw)
    assert decoded_16.encoding == "utf-16-le"
    assert decoded_16.had_bom is True
    assert decoded_16.line_ending == "cr"
    assert decoded_16.text == "a,b\n1,2"

    cp1252_raw = "name\nCaf\xe9\n".encode("cp1252")
    decoded_cp = detect_and_decode(cp1252_raw)
    assert decoded_cp.encoding == "cp1252"
    assert "Café" in decoded_cp.text

    out_bytes = encode_text("a\nb\n", encoding="utf-8")
    assert out_bytes == b"a\nb\n"


def test_csv_and_tsv_edge_cases() -> None:
    raw_csv = "id,,name,name\n1,x,Alice,A2\n2,y,Bob,B2,overflow\n"
    ds, warnings = parse_text(raw_csv, DataFormat.CSV)
    assert ds.columns == ["id", "column_2", "name", "name_2", "extra_1"]
    assert len(ds.rows) == 2
    assert ds.rows[0]["extra_1"] == ""
    assert ds.rows[1]["extra_1"] == "overflow"
    assert len(warnings) == 3

    tsv_text, _ = serialize_dataset(ds, DataFormat.TSV)
    ds2, _ = parse_text(tsv_text, DataFormat.TSV)
    assert ds2.columns == ds.columns
    assert ds2.rows == ds.rows


def test_markdown_table_with_prose_and_escaped_pipes() -> None:
    md = (
        "# Release Matrix\n\n"
        "Summary paragraph.\n\n"
        "| Service | Filter | Notes |\n"
        "| :--- | :---: | ---: |\n"
        "| api | a \\| b | line1<br>line2 |\n"
        "| worker | ok | clean |\n\n"
        "Footer text.\n"
    )
    assert detect_format(text=md) == DataFormat.MARKDOWN
    ds, _ = parse_text(md, DataFormat.MARKDOWN)
    assert ds.columns == ["Service", "Filter", "Notes"]
    assert ds.rows[0]["Filter"] == "a | b"
    assert ds.rows[0]["Notes"] == "line1\nline2"

    rendered, _ = serialize_dataset(ds, DataFormat.MARKDOWN)
    reparsed, _ = parse_text(rendered, DataFormat.MARKDOWN)
    assert reparsed.rows == ds.rows


def test_ini_preserves_case_percent_and_section_names() -> None:
    ini = "[Database]\nHost = db.local\nFormat = 100%s\n\n[Cache]\nHost = redis.local\nTTL = 60\n"
    assert detect_format(text=ini) == DataFormat.INI
    ds, _ = parse_text(ini, DataFormat.INI)
    assert ds.columns == ["_section", "Host", "Format", "TTL"]
    assert ds.rows[0]["_section"] == "Database"
    assert ds.rows[0]["Format"] == "100%s"

    rendered, _ = serialize_dataset(ds, DataFormat.INI)
    assert "[Database]" in rendered
    assert "[Cache]" in rendered
    reparsed, _ = parse_text(rendered, DataFormat.INI)
    assert reparsed.rows == ds.rows


def test_xml_parsing_serialization_attributes_and_xxe_rejection() -> None:
    xml_in = (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        "<records>\n"
        '  <record id="u1"><name>Alice</name><note null="true" /></record>\n'
        '  <record id="u2"><name>Bob</name><note></note></record>\n'
        "</records>\n"
    )
    ds, _ = parse_text(xml_in, DataFormat.XML)
    assert ds.columns == ["@id", "name", "note"]
    assert ds.rows[0] == {"@id": "u1", "name": "Alice", "note": None}
    assert ds.rows[1] == {"@id": "u2", "name": "Bob", "note": ""}

    xml_out, _ = serialize_dataset(ds, DataFormat.XML)
    ds_back, _ = parse_text(xml_out, DataFormat.XML)
    assert ds_back.rows == ds.rows

    xxe = (
        '<?xml version="1.0"?><!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]><r><a/></r>'
    )
    with pytest.raises(ParseError, match="DOCTYPE"):
        parse_text(xxe, DataFormat.XML)


def test_malformed_inputs_raise_parse_errors() -> None:
    with pytest.raises(ParseError, match="Invalid JSON"):
        parse_text("{not-json", DataFormat.JSON)

    with pytest.raises(ParseError, match="line 2"):
        parse_text('{"a": 1}\n{bad}\n', DataFormat.JSONL)

    with pytest.raises(ParseError, match="No valid Markdown pipe table"):
        parse_text("# Just a heading\nNo table here.\n", DataFormat.MARKDOWN)

    with pytest.raises(ParseError, match="Invalid XML"):
        parse_text("<records><unclosed></records>", DataFormat.XML)

    with pytest.raises(UnsupportedFormatError):
        DataFormat.parse("parquet")


def test_deterministic_schema_sniffing_and_coercion(tmp_path: Path) -> None:
    csv_file = tmp_path / "metrics.csv"
    csv_file.write_text(
        "zip_code,count,ratio,active,note\n00701,10,1,true,\n02138,25,2.5,false,ok\n",
        encoding="utf-8",
    )
    engine = ConverterEngine(PathSandbox(tmp_path))
    report = engine.sniff_file("metrics.csv")
    by_name = {col.name: col for col in report.columns}

    # Leading-zero numeric codes stay strings.
    assert by_name["zip_code"].inferred_type == "string"
    assert by_name["count"].inferred_type == "int"
    assert by_name["ratio"].inferred_type == "float"
    assert by_name["active"].inferred_type == "bool"
    assert by_name["note"].inferred_type == "string"
    assert by_name["note"].nullable is True
    assert by_name["note"].null_count == 1

    ds, _ = parse_text(csv_file.read_text(encoding="utf-8"), DataFormat.CSV)
    coerced, warnings = coerce_dataset_types(ds)
    assert coerced.rows[0] == {
        "zip_code": "00701",
        "count": 10,
        "ratio": 1.0,
        "active": True,
        "note": None,
    }
    assert warnings
    schema_after = infer_dataset_schema(coerced)
    assert schema_after[1].inferred_type == "int"


def test_json_wrapped_object_and_jsonl_conversion(tmp_path: Path) -> None:
    src = tmp_path / "wrapped.json"
    src.write_text(
        json.dumps({"items": [{"id": 1, "name": "Alpha"}, {"id": 2, "extra": True}]}),
        encoding="utf-8",
    )
    engine = ConverterEngine(PathSandbox(tmp_path))
    res = engine.convert_file("wrapped.json", "out.jsonl")
    assert res.row_count == 2
    assert res.column_count == 3
    lines = (tmp_path / "out.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    assert json.loads(lines[0]) == {"id": 1, "name": "Alpha", "extra": None}
    assert json.loads(lines[1]) == {"id": 2, "name": None, "extra": True}
