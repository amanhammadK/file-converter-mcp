"""High-level sandboxed conversion, sniffing, preview, batch, and round-trip engine."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any

from fileconv_mcp.encoding import detect_and_decode, encode_text
from fileconv_mcp.formats import detect_format, parse_text, serialize_dataset
from fileconv_mcp.models import (
    FORMAT_DEFAULT_EXTENSIONS,
    BatchItemResult,
    BatchReport,
    ConversionResult,
    DataFormat,
    Dataset,
    FileConvError,
    RoundTripReport,
    SniffReport,
    UnsupportedFormatError,
    ValidationError,
)
from fileconv_mcp.sandbox import PathSandbox
from fileconv_mcp.schema import coerce_dataset_types, infer_dataset_schema


def _canonical_value_str(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (dict, list)):
        return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return str(value)


def _runtime_type_name(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, int):
        return "int"
    if isinstance(value, float):
        return "float"
    if isinstance(value, str):
        return "str"
    if isinstance(value, list):
        return "array"
    if isinstance(value, dict):
        return "object"
    return type(value).__name__


class ConverterEngine:
    """Orchestrates sandboxed structured-data operations."""

    def __init__(self, sandbox: PathSandbox, *, allow_overwrite: bool = False) -> None:
        self.sandbox = sandbox
        self.allow_overwrite = allow_overwrite

    def _resolve_format(
        self,
        explicit: str | DataFormat | None,
        *,
        path: Path | None = None,
        text: str | None = None,
    ) -> DataFormat:
        if explicit is not None:
            return explicit if isinstance(explicit, DataFormat) else DataFormat.parse(explicit)
        return detect_format(path=path, text=text)

    def _atomic_write(self, target: Path, data: bytes) -> None:
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_path = tempfile.mkstemp(prefix=".fileconv_", dir=str(target.parent))
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(data)
            os.replace(tmp_path, target)
        except Exception:
            if os.path.exists(tmp_path):
                os.unlink(tmp_path)
            raise

    def sniff_file(
        self,
        source_path: str | Path,
        *,
        source_format: str | None = None,
        encoding: str | None = None,
        delimiter: str | None = None,
    ) -> SniffReport:
        """Inspect a sandboxed file and return format, encoding, and column schema."""
        resolved = self.sandbox.resolve_path(source_path, must_exist=True, expect_file=True)
        raw = resolved.read_bytes()
        decoded = detect_and_decode(raw, preferred_encoding=encoding)
        fmt = self._resolve_format(source_format, path=resolved, text=decoded.text)
        dataset, warnings = parse_text(decoded.text, fmt, delimiter=delimiter)
        columns = infer_dataset_schema(dataset)

        return SniffReport(
            path=self.sandbox.display_path(resolved),
            format=fmt.value,
            encoding=decoded.encoding,
            had_bom=decoded.had_bom,
            line_ending=decoded.line_ending,
            row_count=dataset.row_count,
            column_count=dataset.column_count,
            columns=columns,
            warnings=warnings,
        )

    def preview_conversion(
        self,
        source_path: str | Path,
        target_format: str,
        *,
        source_format: str | None = None,
        encoding: str | None = None,
        max_rows: int = 20,
        infer_types: bool = False,
        delimiter: str | None = None,
    ) -> dict[str, Any]:
        """Dry-run conversion returning rendered preview output and schema without writing."""
        if max_rows < 1:
            raise ValidationError("max_rows must be >= 1.")

        resolved = self.sandbox.resolve_path(source_path, must_exist=True, expect_file=True)
        raw = resolved.read_bytes()
        decoded = detect_and_decode(raw, preferred_encoding=encoding)
        src_fmt = self._resolve_format(source_format, path=resolved, text=decoded.text)
        dst_fmt = self._resolve_format(target_format)

        dataset, warnings = parse_text(decoded.text, src_fmt, delimiter=delimiter)
        if infer_types:
            dataset, coerce_warnings = coerce_dataset_types(dataset)
            warnings.extend(coerce_warnings)

        schema = infer_dataset_schema(dataset)
        preview_ds = Dataset(
            columns=list(dataset.columns),
            rows=dataset.rows[:max_rows],
            source_format=dataset.source_format,
            metadata=dict(dataset.metadata),
        )
        preview_text, ser_warnings = serialize_dataset(preview_ds, dst_fmt, delimiter=delimiter)
        warnings.extend(ser_warnings)

        return {
            "source_path": self.sandbox.display_path(resolved),
            "source_format": src_fmt.value,
            "target_format": dst_fmt.value,
            "source_encoding": decoded.encoding,
            "had_bom": decoded.had_bom,
            "line_ending": decoded.line_ending,
            "total_rows": dataset.row_count,
            "preview_rows": preview_ds.row_count,
            "column_count": dataset.column_count,
            "truncated": dataset.row_count > max_rows,
            "dry_run": True,
            "schema": [col.to_dict() for col in schema],
            "warnings": warnings,
            "preview_text": preview_text,
        }

    def convert_file(
        self,
        source_path: str | Path,
        target_path: str | Path,
        *,
        source_format: str | None = None,
        target_format: str | None = None,
        source_encoding: str | None = None,
        target_encoding: str = "utf-8",
        infer_types: bool = False,
        overwrite: bool | None = None,
        delimiter: str | None = None,
    ) -> ConversionResult:
        """Convert a single sandboxed file and atomically write the target output."""
        src_resolved = self.sandbox.resolve_path(source_path, must_exist=True, expect_file=True)
        dst_resolved = self.sandbox.resolve_path(target_path, must_exist=False)

        if dst_resolved.exists() and dst_resolved.is_dir():
            raise ValidationError(
                f"Target path is a directory: {self.sandbox.display_path(dst_resolved)}"
            )

        effective_overwrite = self.allow_overwrite if overwrite is None else overwrite
        if dst_resolved.exists() and not effective_overwrite:
            raise ValidationError(
                f"Target file already exists: {self.sandbox.display_path(dst_resolved)}. "
                "Pass overwrite=true / --overwrite to replace it."
            )

        raw = src_resolved.read_bytes()
        decoded = detect_and_decode(raw, preferred_encoding=source_encoding)
        src_fmt = self._resolve_format(source_format, path=src_resolved, text=decoded.text)
        dst_fmt = self._resolve_format(target_format, path=dst_resolved)

        dataset, warnings = parse_text(decoded.text, src_fmt, delimiter=delimiter)
        if infer_types:
            dataset, coerce_warnings = coerce_dataset_types(dataset)
            warnings.extend(coerce_warnings)

        rendered, ser_warnings = serialize_dataset(dataset, dst_fmt, delimiter=delimiter)
        warnings.extend(ser_warnings)

        out_bytes = encode_text(rendered, encoding=target_encoding, line_ending="\n")
        self._atomic_write(dst_resolved, out_bytes)

        return ConversionResult(
            source_path=self.sandbox.display_path(src_resolved),
            target_path=self.sandbox.display_path(dst_resolved),
            source_format=src_fmt.value,
            target_format=dst_fmt.value,
            source_encoding=decoded.encoding,
            target_encoding=target_encoding,
            row_count=dataset.row_count,
            column_count=dataset.column_count,
            bytes_written=len(out_bytes),
            warnings=warnings,
            dry_run=False,
        )

    def validate_roundtrip(
        self,
        source_path: str | Path,
        target_format: str,
        *,
        source_format: str | None = None,
        encoding: str | None = None,
        infer_types: bool = False,
        delimiter: str | None = None,
        max_diffs: int = 50,
    ) -> RoundTripReport:
        """Convert source -> target -> source in memory and report fidelity diffs."""
        resolved = self.sandbox.resolve_path(source_path, must_exist=True, expect_file=True)
        raw = resolved.read_bytes()
        decoded = detect_and_decode(raw, preferred_encoding=encoding)
        src_fmt = self._resolve_format(source_format, path=resolved, text=decoded.text)
        dst_fmt = self._resolve_format(target_format)

        warnings: list[str] = []
        src_dataset, parse_warnings = parse_text(decoded.text, src_fmt, delimiter=delimiter)
        warnings.extend(parse_warnings)

        working_ds = src_dataset
        if infer_types:
            working_ds, coerce_warnings = coerce_dataset_types(working_ds)
            warnings.extend(coerce_warnings)

        mid_text, ser1_warnings = serialize_dataset(working_ds, dst_fmt, delimiter=delimiter)
        warnings.extend(ser1_warnings)
        mid_dataset, parse2_warnings = parse_text(mid_text, dst_fmt, delimiter=delimiter)
        warnings.extend(parse2_warnings)

        rt_text, ser2_warnings = serialize_dataset(mid_dataset, src_fmt, delimiter=delimiter)
        warnings.extend(ser2_warnings)
        rt_dataset, parse3_warnings = parse_text(rt_text, src_fmt, delimiter=delimiter)
        warnings.extend(parse3_warnings)

        src_cols = list(src_dataset.columns)
        rt_cols = list(rt_dataset.columns)
        src_col_set = set(src_cols)
        rt_col_set = set(rt_cols)
        missing_cols = [c for c in src_cols if c not in rt_col_set]
        extra_cols = [c for c in rt_cols if c not in src_col_set]
        shared_cols = [c for c in src_cols if c in rt_col_set]

        type_change_counts: dict[tuple[str, str, str], int] = {}
        cell_diffs: list[dict[str, Any]] = []

        compared_rows = min(src_dataset.row_count, rt_dataset.row_count)
        for row_idx in range(compared_rows):
            src_row = src_dataset.rows[row_idx]
            rt_row = rt_dataset.rows[row_idx]
            for col in shared_cols:
                a = src_row.get(col)
                b = rt_row.get(col)
                if type(a) is type(b) and a == b:
                    continue

                a_type = _runtime_type_name(a)
                b_type = _runtime_type_name(b)
                if a_type != b_type:
                    key = (col, a_type, b_type)
                    type_change_counts[key] = type_change_counts.get(key, 0) + 1

                if (
                    _canonical_value_str(a) != _canonical_value_str(b)
                    and len(cell_diffs) < max_diffs
                ):
                    cell_diffs.append(
                        {
                            "row": row_idx,
                            "column": col,
                            "original": a,
                            "roundtrip": b,
                        }
                    )

        type_changes = [
            {
                "column": col,
                "from_type": from_t,
                "to_type": to_t,
                "count": count,
            }
            for (col, from_t, to_t), count in sorted(type_change_counts.items())
        ]

        structure_equal = (
            src_dataset.row_count == rt_dataset.row_count and not missing_cols and not extra_cols
        )
        lossless_values = structure_equal and len(cell_diffs) == 0
        lossless_types = lossless_values and len(type_changes) == 0

        return RoundTripReport(
            source_path=self.sandbox.display_path(resolved),
            source_format=src_fmt.value,
            target_format=dst_fmt.value,
            lossless_values=lossless_values,
            lossless_types=lossless_types,
            source_rows=src_dataset.row_count,
            roundtrip_rows=rt_dataset.row_count,
            source_columns=src_cols,
            roundtrip_columns=rt_cols,
            missing_columns=missing_cols,
            extra_columns=extra_cols,
            type_changes=type_changes,
            cell_diffs=cell_diffs,
            warnings=warnings,
        )

    def batch_convert(
        self,
        source_dir: str | Path,
        target_dir: str | Path,
        target_format: str,
        *,
        source_format: str | None = None,
        glob_pattern: str = "*",
        recursive: bool = False,
        overwrite: bool | None = None,
        dry_run: bool = False,
        infer_types: bool = False,
        target_encoding: str = "utf-8",
        delimiter: str | None = None,
    ) -> BatchReport:
        """Convert matching files inside a sandboxed source directory to target_dir."""
        src_root = self.sandbox.resolve_path(source_dir, must_exist=True, expect_dir=True)
        dst_root = self.sandbox.resolve_path(target_dir, must_exist=False)
        if dst_root.exists() and not dst_root.is_dir():
            raise ValidationError(
                f"Target directory path is a file: {self.sandbox.display_path(dst_root)}"
            )

        dst_fmt = self._resolve_format(target_format)
        explicit_src_fmt = DataFormat.parse(source_format) if source_format else None
        dst_ext = FORMAT_DEFAULT_EXTENSIONS[dst_fmt]
        effective_overwrite = self.allow_overwrite if overwrite is None else overwrite

        iterator = src_root.rglob(glob_pattern) if recursive else src_root.glob(glob_pattern)
        candidates = sorted(
            (p for p in iterator if not p.is_dir()),
            key=lambda p: p.relative_to(src_root).as_posix(),
        )

        items: list[BatchItemResult] = []
        converted = 0
        skipped = 0
        failed = 0

        for candidate in candidates:
            rel = candidate.relative_to(src_root)
            rel_display = self.sandbox.display_path(src_root / rel)

            try:
                safe_src = self.sandbox.resolve_path(candidate, must_exist=True, expect_file=True)
            except FileConvError as exc:
                failed += 1
                items.append(
                    BatchItemResult(
                        source_path=rel_display,
                        target_path=None,
                        status="failed",
                        error=str(exc),
                    )
                )
                continue

            if explicit_src_fmt is not None:
                item_src_fmt = explicit_src_fmt
            else:
                try:
                    item_src_fmt = detect_format(path=safe_src)
                except UnsupportedFormatError:
                    skipped += 1
                    items.append(
                        BatchItemResult(
                            source_path=self.sandbox.display_path(safe_src),
                            target_path=None,
                            status="skipped",
                            error="Unrecognized file extension.",
                        )
                    )
                    continue

            target_rel = rel.with_suffix(dst_ext)
            target_candidate = dst_root / target_rel

            try:
                safe_dst = self.sandbox.resolve_path(target_candidate, must_exist=False)
            except FileConvError as exc:
                failed += 1
                items.append(
                    BatchItemResult(
                        source_path=self.sandbox.display_path(safe_src),
                        target_path=None,
                        status="failed",
                        source_format=item_src_fmt.value,
                        target_format=dst_fmt.value,
                        error=str(exc),
                    )
                )
                continue

            if safe_src == safe_dst:
                skipped += 1
                items.append(
                    BatchItemResult(
                        source_path=self.sandbox.display_path(safe_src),
                        target_path=self.sandbox.display_path(safe_dst),
                        status="skipped",
                        source_format=item_src_fmt.value,
                        target_format=dst_fmt.value,
                        error="Source and target paths are identical.",
                    )
                )
                continue

            if safe_dst.exists() and not effective_overwrite:
                skipped += 1
                items.append(
                    BatchItemResult(
                        source_path=self.sandbox.display_path(safe_src),
                        target_path=self.sandbox.display_path(safe_dst),
                        status="skipped",
                        source_format=item_src_fmt.value,
                        target_format=dst_fmt.value,
                        error="Target exists and overwrite is disabled.",
                    )
                )
                continue

            try:
                if dry_run:
                    preview = self.preview_conversion(
                        safe_src,
                        dst_fmt.value,
                        source_format=item_src_fmt.value,
                        infer_types=infer_types,
                        delimiter=delimiter,
                    )
                    converted += 1
                    items.append(
                        BatchItemResult(
                            source_path=self.sandbox.display_path(safe_src),
                            target_path=self.sandbox.display_path(safe_dst),
                            status="dry_run",
                            source_format=item_src_fmt.value,
                            target_format=dst_fmt.value,
                            row_count=preview["total_rows"],
                            bytes_written=0,
                            warnings=preview["warnings"],
                        )
                    )
                else:
                    result = self.convert_file(
                        safe_src,
                        safe_dst,
                        source_format=item_src_fmt.value,
                        target_format=dst_fmt.value,
                        target_encoding=target_encoding,
                        infer_types=infer_types,
                        overwrite=effective_overwrite,
                        delimiter=delimiter,
                    )
                    converted += 1
                    items.append(
                        BatchItemResult(
                            source_path=result.source_path,
                            target_path=result.target_path,
                            status="converted",
                            source_format=result.source_format,
                            target_format=result.target_format,
                            row_count=result.row_count,
                            bytes_written=result.bytes_written,
                            warnings=result.warnings,
                        )
                    )
            except (FileConvError, OSError) as exc:
                failed += 1
                items.append(
                    BatchItemResult(
                        source_path=self.sandbox.display_path(safe_src),
                        target_path=self.sandbox.display_path(safe_dst),
                        status="failed",
                        source_format=item_src_fmt.value,
                        target_format=dst_fmt.value,
                        error=str(exc),
                    )
                )

        return BatchReport(
            source_dir=self.sandbox.display_path(src_root),
            target_dir=self.sandbox.display_path(dst_root),
            target_format=dst_fmt.value,
            dry_run=dry_run,
            total_files=len(candidates),
            converted=converted,
            skipped=skipped,
            failed=failed,
            items=items,
        )
