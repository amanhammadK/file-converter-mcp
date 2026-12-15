"""Cross-format conversion matrix and XML/INI edge-case tests."""

from __future__ import annotations

from pathlib import Path

import pytest

from fileconv_mcp.engine import ConverterEngine
from fileconv_mcp.formats import parse_text, serialize_dataset
from fileconv_mcp.models import FORMAT_DEFAULT_EXTENSIONS, DataFormat, Dataset
from fileconv_mcp.sandbox import PathSandbox

ALL_FORMATS = list(DataFormat)


@pytest.mark.parametrize("target_fmt", ALL_FORMATS)
def test_csv_to_every_format_and_back_preserves_rows(
    tmp_path: Path, target_fmt: DataFormat
) -> None:
    src = tmp_path / "source.csv"
    src.write_text(
        "id,name,region\n1,Alice,us-east\n2,Bob,eu-west\n",
        encoding="utf-8",
    )
    engine = ConverterEngine(PathSandbox(tmp_path))

    ext = FORMAT_DEFAULT_EXTENSIONS[target_fmt]
    out_name = f"converted{ext}"
    result = engine.convert_file("source.csv", out_name, target_format=target_fmt.value)
    assert result.row_count == 2
    assert result.bytes_written > 0

    back = engine.convert_file(out_name, "roundtrip.csv", target_format="csv", overwrite=True)
    assert back.row_count == 2

    ds, _ = parse_text((tmp_path / "roundtrip.csv").read_text(encoding="utf-8"), DataFormat.CSV)
    assert [row["id"] for row in ds.rows] == ["1", "2"]
    assert [row["name"] for row in ds.rows] == ["Alice", "Bob"]
    assert [row["region"] for row in ds.rows] == ["us-east", "eu-west"]


def test_xml_tag_sanitization_and_single_record_parsing() -> None:
    ds = Dataset(
        columns=["1st col", "xml_note", "good_name"],
        rows=[{"1st col": "v1", "xml_note": "v2", "good_name": "v3"}],
    )
    xml_text, warnings = serialize_dataset(ds, DataFormat.XML)
    assert len(warnings) == 2
    assert "<f_1st_col>v1</f_1st_col>" in xml_text
    assert "<f_xml_note>v2</f_xml_note>" in xml_text

    single_xml = "<config><host>127.0.0.1</host><port>8080</port></config>"
    parsed, _ = parse_text(single_xml, DataFormat.XML)
    assert parsed.row_count == 1
    assert parsed.rows[0] == {"host": "127.0.0.1", "port": "8080"}


def test_cli_text_outputs_for_batch_and_convert(tmp_path: Path, capsys) -> None:
    from fileconv_mcp.cli import EXIT_OK, main

    in_dir = tmp_path / "src"
    in_dir.mkdir()
    (in_dir / "t.csv").write_text("k,v\nx,10\n", encoding="utf-8")

    assert main(["convert", "src/t.csv", "out.md", "--root", str(tmp_path)]) == EXIT_OK
    out_text = capsys.readouterr().out
    assert "Converted src/t.csv (csv) -> out.md (markdown)" in out_text

    assert (
        main(
            [
                "batch",
                "src",
                "batch_out",
                "--to",
                "xml",
                "--root",
                str(tmp_path),
            ]
        )
        == EXIT_OK
    )
    batch_text = capsys.readouterr().out
    assert "[BATCH] src -> batch_out (target: xml)" in batch_text
    assert (tmp_path / "batch_out" / "t.xml").exists()
