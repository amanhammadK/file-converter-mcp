"""Tests for sandbox enforcement, dry-run preview, batch conversion, and round-trip checks."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from fileconv_mcp.engine import ConverterEngine
from fileconv_mcp.models import SandboxViolationError, ValidationError
from fileconv_mcp.sandbox import PathSandbox


def test_sandbox_blocks_traversal_absolute_and_nul(tmp_path: Path) -> None:
    jail_dir = tmp_path / "jail"
    jail_dir.mkdir()
    outside = tmp_path / "secret.csv"
    outside.write_text("a,b\n1,2\n", encoding="utf-8")

    sandbox = PathSandbox(jail_dir)
    with pytest.raises(SandboxViolationError):
        sandbox.resolve_path("../secret.csv")

    with pytest.raises(SandboxViolationError):
        sandbox.resolve_path(str(outside))

    with pytest.raises(SandboxViolationError):
        sandbox.resolve_path("data\x00.csv")


def test_sandbox_blocks_symlink_escape(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    jail_dir = tmp_path / "jail"
    jail_dir.mkdir()
    outside = tmp_path / "outside.csv"
    outside.write_text("k,v\n1,2\n", encoding="utf-8")

    link = jail_dir / "escape.csv"
    sandbox = PathSandbox(jail_dir)

    try:
        os.symlink(outside, link)
    except OSError:
        # On Windows hosts without symlink privileges, simulate realpath resolving outside jail.
        real_realpath = os.path.realpath
        target_str = str(link)

        def fake_realpath(path: str) -> str:
            if os.path.normcase(path) == os.path.normcase(target_str):
                return real_realpath(str(outside))
            return real_realpath(path)

        monkeypatch.setattr(os.path, "realpath", fake_realpath)

    with pytest.raises(SandboxViolationError):
        sandbox.resolve_path("escape.csv")


def test_convert_overwrite_guard_and_preview_dry_run(tmp_path: Path) -> None:
    src = tmp_path / "users.csv"
    src.write_text("id,name\n1,Alice\n2,Bob\n3,Carol\n", encoding="utf-8")

    engine = ConverterEngine(PathSandbox(tmp_path))

    preview = engine.preview_conversion("users.csv", "markdown", max_rows=2)
    assert preview["dry_run"] is True
    assert preview["total_rows"] == 3
    assert preview["preview_rows"] == 2
    assert preview["truncated"] is True
    assert "| Alice |" in preview["preview_text"]
    assert "Carol" not in preview["preview_text"]
    assert not (tmp_path / "users.md").exists()

    first = engine.convert_file("users.csv", "users.json")
    assert first.row_count == 3
    assert (tmp_path / "users.json").exists()

    with pytest.raises(ValidationError, match="already exists"):
        engine.convert_file("users.csv", "users.json")

    second = engine.convert_file("users.csv", "users.json", overwrite=True, infer_types=True)
    assert second.row_count == 3
    loaded = json.loads((tmp_path / "users.json").read_text(encoding="utf-8"))
    assert loaded[0] == {"id": 1, "name": "Alice"}


def test_roundtrip_validation_lossless_and_type_coercion(tmp_path: Path) -> None:
    engine = ConverterEngine(PathSandbox(tmp_path))

    json_file = tmp_path / "typed.json"
    json_file.write_text(
        json.dumps(
            [
                {"id": 1, "name": "Alice", "active": True, "note": None},
                {"id": 2, "name": "Bob", "active": False, "note": "ok"},
            ]
        ),
        encoding="utf-8",
    )

    # JSON -> JSONL -> JSON preserves both values and types.
    rt_jsonl = engine.validate_roundtrip("typed.json", "jsonl")
    assert rt_jsonl.lossless_values is True
    assert rt_jsonl.lossless_types is True
    assert rt_jsonl.type_changes == []
    assert rt_jsonl.cell_diffs == []

    # JSON -> CSV -> JSON preserves canonical values but stringifies types.
    rt_csv = engine.validate_roundtrip("typed.json", "csv")
    assert rt_csv.lossless_values is True
    assert rt_csv.lossless_types is False
    changed_cols = {tc["column"] for tc in rt_csv.type_changes}
    assert changed_cols == {"id", "active", "note"}

    # CSV -> XML -> CSV is completely lossless for strings.
    csv_file = tmp_path / "plain.csv"
    csv_file.write_text("id,name,city\n1,Alice,Lahore\n2,Bob,Karachi\n", encoding="utf-8")
    rt_xml = engine.validate_roundtrip("plain.csv", "xml")
    assert rt_xml.lossless_values is True
    assert rt_xml.lossless_types is True


def test_batch_conversion_recursive_and_dry_run(tmp_path: Path) -> None:
    in_dir = tmp_path / "in"
    sub_dir = in_dir / "nested"
    sub_dir.mkdir(parents=True)

    (in_dir / "a.csv").write_text("id,val\n1,one\n", encoding="utf-8")
    (sub_dir / "b.tsv").write_text("id\tval\n2\ttwo\n", encoding="utf-8")
    (in_dir / "notes.txt").write_text("ignored file", encoding="utf-8")

    engine = ConverterEngine(PathSandbox(tmp_path))

    dry = engine.batch_convert("in", "out", "json", recursive=True, dry_run=True)
    assert dry.dry_run is True
    assert dry.converted == 2
    assert dry.skipped == 1
    assert dry.failed == 0
    assert not (tmp_path / "out").exists()

    real = engine.batch_convert("in", "out", "json", recursive=True, dry_run=False)
    assert real.converted == 2
    assert real.skipped == 1
    assert real.failed == 0
    assert (tmp_path / "out" / "a.json").exists()
    assert (tmp_path / "out" / "nested" / "b.json").exists()

    # Second run without overwrite skips existing files cleanly.
    rerun = engine.batch_convert("in", "out", "json", recursive=True, overwrite=False)
    assert rerun.converted == 0
    assert rerun.skipped == 3
    assert rerun.failed == 0
