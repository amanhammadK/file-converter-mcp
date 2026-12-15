"""Command-line interface for file-converter-mcp (fileconv-mcp)."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from fileconv_mcp import __version__
from fileconv_mcp.engine import ConverterEngine
from fileconv_mcp.mcp_server import MCPServer
from fileconv_mcp.models import (
    FORMAT_INFO,
    BatchReport,
    ConversionResult,
    DataFormat,
    FileConvError,
    RoundTripReport,
    SandboxViolationError,
    SniffReport,
)
from fileconv_mcp.sandbox import PathSandbox

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_SANDBOX = 3
EXIT_ROUNDTRIP_MISMATCH = 4

_FORMAT_CHOICES = [fmt.value for fmt in DataFormat]


def _print_json(payload: Any) -> None:
    print(json.dumps(payload, indent=2, ensure_ascii=False))


def _format_sniff_text(report: SniffReport) -> str:
    lines = [
        f"File:     {report.path}",
        f"Format:   {report.format}",
        f"Encoding: {report.encoding}" + (" (BOM stripped)" if report.had_bom else ""),
        f"Newlines: {report.line_ending}",
        f"Shape:    {report.row_count} rows x {report.column_count} columns",
    ]
    if report.columns:
        lines.append("")
        lines.append("Columns:")
        name_w = max(len("NAME"), *(len(c.name) for c in report.columns))
        type_w = max(len("TYPE"), *(len(c.inferred_type) for c in report.columns))
        lines.append(f"  {'NAME'.ljust(name_w)}  {'TYPE'.ljust(type_w)}  NULLS  UNIQUE  SAMPLES")
        for col in report.columns:
            samples = ", ".join(repr(s) for s in col.sample_values)
            lines.append(
                f"  {col.name.ljust(name_w)}  {col.inferred_type.ljust(type_w)}  "
                f"{str(col.null_count).rjust(5)}  {str(col.unique_count).rjust(6)}  {samples}"
            )
    if report.warnings:
        lines.append("")
        lines.append("Warnings:")
        for warn in report.warnings:
            lines.append(f"  - {warn}")
    return "\n".join(lines)


def _format_conversion_text(result: ConversionResult) -> str:
    lines = [
        f"Converted {result.source_path} ({result.source_format}) -> "
        f"{result.target_path} ({result.target_format})",
        f"Rows: {result.row_count} | Columns: {result.column_count} | "
        f"Bytes: {result.bytes_written} | "
        f"Encoding: {result.source_encoding} -> {result.target_encoding}",
    ]
    if result.warnings:
        lines.append("Warnings:")
        for warn in result.warnings:
            lines.append(f"  - {warn}")
    return "\n".join(lines)


def _format_roundtrip_text(report: RoundTripReport) -> str:
    status = (
        "LOSSLESS (values + types)"
        if report.is_lossless
        else ("LOSSLESS VALUES (type coercion detected)" if report.lossless_values else "LOSSY")
    )
    lines = [
        f"Round-trip: {report.source_path} "
        f"({report.source_format} -> {report.target_format} -> {report.source_format})",
        f"Status:     {status}",
        f"Rows:       {report.source_rows} -> {report.roundtrip_rows}",
        f"Columns:    {len(report.source_columns)} -> {len(report.roundtrip_columns)}",
    ]
    if report.missing_columns:
        lines.append(f"Missing columns: {', '.join(report.missing_columns)}")
    if report.extra_columns:
        lines.append(f"Extra columns:   {', '.join(report.extra_columns)}")
    if report.type_changes:
        lines.append("Type changes:")
        for tc in report.type_changes:
            lines.append(
                f"  - {tc['column']}: {tc['from_type']} -> {tc['to_type']} ({tc['count']} cells)"
            )
    if report.cell_diffs:
        lines.append(f"Cell diffs (showing {len(report.cell_diffs)}):")
        for diff in report.cell_diffs[:10]:
            lines.append(
                f"  - row {diff['row']}, col '{diff['column']}': "
                f"{diff['original']!r} -> {diff['roundtrip']!r}"
            )
    if report.warnings:
        lines.append("Warnings:")
        for warn in report.warnings:
            lines.append(f"  - {warn}")
    return "\n".join(lines)


def _format_batch_text(report: BatchReport) -> str:
    mode = "DRY-RUN" if report.dry_run else "BATCH"
    lines = [
        f"[{mode}] {report.source_dir} -> {report.target_dir} (target: {report.target_format})",
        f"Total: {report.total_files} | Converted: {report.converted} | "
        f"Skipped: {report.skipped} | Failed: {report.failed}",
    ]
    for item in report.items:
        target_part = f" -> {item.target_path}" if item.target_path else ""
        err_part = f" ({item.error})" if item.error else ""
        lines.append(f"  [{item.status}] {item.source_path}{target_part}{err_part}")
    return "\n".join(lines)


def _format_formats_text() -> str:
    lines = ["Supported structured data formats:"]
    for info in FORMAT_INFO:
        exts = ", ".join(info["extensions"])
        flags = []
        if info["typed_values"]:
            flags.append("typed")
        if info["supports_nested"]:
            flags.append("nested")
        cap = f" [{', '.join(flags)}]" if flags else ""
        lines.append(f"  {info['format'].ljust(10)} {exts.ljust(18)} {info['description']}{cap}")
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    """Build the top-level CLI argument parser."""
    parser = argparse.ArgumentParser(
        prog="fileconv-mcp",
        description=(
            "Sandboxed structured-data converter CLI and stdio MCP server across "
            "CSV, TSV, JSON, JSONL, Markdown tables, INI, and flat XML."
        ),
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"fileconv-mcp {__version__}",
    )

    subparsers = parser.add_subparsers(dest="command", required=True)

    # convert
    p_conv = subparsers.add_parser("convert", help="Convert a single file between formats.")
    p_conv.add_argument("source", help="Source file path inside sandbox root.")
    p_conv.add_argument("target", help="Target output file path inside sandbox root.")
    p_conv.add_argument(
        "--from", dest="source_format", choices=_FORMAT_CHOICES, help="Source format override."
    )
    p_conv.add_argument(
        "--to", dest="target_format", choices=_FORMAT_CHOICES, help="Target format override."
    )
    p_conv.add_argument(
        "--root", default=".", help="Sandbox root directory (default: current directory)."
    )
    p_conv.add_argument("--source-encoding", help="Override source text encoding.")
    p_conv.add_argument(
        "--encoding", default="utf-8", help="Output text encoding (default: utf-8)."
    )
    p_conv.add_argument("--delimiter", help="Single-character delimiter for CSV/TSV.")
    p_conv.add_argument(
        "--infer-types", action="store_true", help="Coerce string columns to inferred scalar types."
    )
    p_conv.add_argument(
        "--overwrite", action="store_true", help="Allow overwriting an existing target file."
    )
    p_conv.add_argument("--json", action="store_true", dest="as_json", help="Emit JSON output.")

    # preview
    p_prev = subparsers.add_parser(
        "preview", help="Dry-run conversion preview without writing to disk."
    )
    p_prev.add_argument("source", help="Source file path inside sandbox root.")
    p_prev.add_argument(
        "--to", dest="target_format", required=True, choices=_FORMAT_CHOICES, help="Target format."
    )
    p_prev.add_argument(
        "--from", dest="source_format", choices=_FORMAT_CHOICES, help="Source format override."
    )
    p_prev.add_argument(
        "--root", default=".", help="Sandbox root directory (default: current directory)."
    )
    p_prev.add_argument("--encoding", help="Override source text encoding.")
    p_prev.add_argument("--delimiter", help="Single-character delimiter for CSV/TSV.")
    p_prev.add_argument(
        "--max-rows", type=int, default=20, help="Maximum rows in preview (default: 20)."
    )
    p_prev.add_argument(
        "--infer-types", action="store_true", help="Coerce string columns to inferred scalar types."
    )
    p_prev.add_argument("--json", action="store_true", dest="as_json", help="Emit JSON output.")

    # sniff
    p_sniff = subparsers.add_parser(
        "sniff", help="Detect format, encoding, and column schema of a file."
    )
    p_sniff.add_argument("source", help="Source file path inside sandbox root.")
    p_sniff.add_argument(
        "--from", dest="source_format", choices=_FORMAT_CHOICES, help="Source format override."
    )
    p_sniff.add_argument(
        "--root", default=".", help="Sandbox root directory (default: current directory)."
    )
    p_sniff.add_argument("--encoding", help="Override source text encoding.")
    p_sniff.add_argument("--delimiter", help="Single-character delimiter for CSV/TSV.")
    p_sniff.add_argument("--json", action="store_true", dest="as_json", help="Emit JSON output.")

    # batch
    p_batch = subparsers.add_parser("batch", help="Batch-convert matching files in a directory.")
    p_batch.add_argument("source_dir", help="Source directory inside sandbox root.")
    p_batch.add_argument("target_dir", help="Target directory inside sandbox root.")
    p_batch.add_argument(
        "--to", dest="target_format", required=True, choices=_FORMAT_CHOICES, help="Target format."
    )
    p_batch.add_argument(
        "--from", dest="source_format", choices=_FORMAT_CHOICES, help="Source format override."
    )
    p_batch.add_argument(
        "--root", default=".", help="Sandbox root directory (default: current directory)."
    )
    p_batch.add_argument(
        "--glob", dest="glob_pattern", default="*", help="Glob pattern (default: '*')."
    )
    p_batch.add_argument("--recursive", action="store_true", help="Recurse into subdirectories.")
    p_batch.add_argument(
        "--overwrite", action="store_true", help="Overwrite existing target files."
    )
    p_batch.add_argument(
        "--dry-run", action="store_true", help="Preview batch plan without writing files."
    )
    p_batch.add_argument(
        "--infer-types", action="store_true", help="Coerce string columns to inferred scalar types."
    )
    p_batch.add_argument(
        "--encoding", default="utf-8", help="Output text encoding (default: utf-8)."
    )
    p_batch.add_argument("--delimiter", help="Single-character delimiter for CSV/TSV.")
    p_batch.add_argument("--json", action="store_true", dest="as_json", help="Emit JSON output.")

    # roundtrip
    p_rt = subparsers.add_parser(
        "roundtrip", help="Validate lossless source -> target -> source round-trip."
    )
    p_rt.add_argument("source", help="Source file path inside sandbox root.")
    p_rt.add_argument(
        "--to",
        dest="target_format",
        required=True,
        choices=_FORMAT_CHOICES,
        help="Intermediate format.",
    )
    p_rt.add_argument(
        "--from", dest="source_format", choices=_FORMAT_CHOICES, help="Source format override."
    )
    p_rt.add_argument(
        "--root", default=".", help="Sandbox root directory (default: current directory)."
    )
    p_rt.add_argument("--encoding", help="Override source text encoding.")
    p_rt.add_argument("--delimiter", help="Single-character delimiter for CSV/TSV.")
    p_rt.add_argument(
        "--infer-types", action="store_true", help="Coerce string columns before round-tripping."
    )
    p_rt.add_argument(
        "--strict-types",
        action="store_true",
        help="Require exact Python scalar type preservation in addition to value equality.",
    )
    p_rt.add_argument("--json", action="store_true", dest="as_json", help="Emit JSON output.")

    # formats
    p_fmt = subparsers.add_parser("formats", help="List supported structured data formats.")
    p_fmt.add_argument("--json", action="store_true", dest="as_json", help="Emit JSON output.")

    # serve
    p_serve = subparsers.add_parser("serve", help="Run the stdio JSON-RPC 2.0 MCP server.")
    p_serve.add_argument(
        "--root",
        default=".",
        help="Sandbox root directory enforced for all MCP tool calls (default: current directory).",
    )
    p_serve.add_argument(
        "--allow-overwrite",
        action="store_true",
        help="Default overwrite policy for convert_file / convert_batch tool calls.",
    )

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint returning a process exit code."""
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "formats":
        if args.as_json:
            _print_json({"formats": FORMAT_INFO})
        else:
            print(_format_formats_text())
        return EXIT_OK

    try:
        sandbox = PathSandbox(Path(args.root))
        allow_overwrite = getattr(args, "allow_overwrite", False)
        engine = ConverterEngine(sandbox, allow_overwrite=allow_overwrite)

        if args.command == "serve":
            server = MCPServer(engine)
            server.serve()
            return EXIT_OK

        if args.command == "sniff":
            report = engine.sniff_file(
                args.source,
                source_format=args.source_format,
                encoding=args.encoding,
                delimiter=args.delimiter,
            )
            if args.as_json:
                _print_json(report.to_dict())
            else:
                print(_format_sniff_text(report))
            return EXIT_OK

        if args.command == "preview":
            preview = engine.preview_conversion(
                args.source,
                args.target_format,
                source_format=args.source_format,
                encoding=args.encoding,
                max_rows=args.max_rows,
                infer_types=args.infer_types,
                delimiter=args.delimiter,
            )
            if args.as_json:
                _print_json(preview)
            else:
                print(
                    f"[DRY-RUN] {preview['source_path']} ({preview['source_format']}) -> "
                    f"{preview['target_format']} "
                    f"({preview['preview_rows']}/{preview['total_rows']} rows)"
                )
                print()
                print(preview["preview_text"], end="")
                if preview["warnings"]:
                    print("\nWarnings:")
                    for warn in preview["warnings"]:
                        print(f"  - {warn}")
            return EXIT_OK

        if args.command == "convert":
            result = engine.convert_file(
                args.source,
                args.target,
                source_format=args.source_format,
                target_format=args.target_format,
                source_encoding=args.source_encoding,
                target_encoding=args.encoding,
                infer_types=args.infer_types,
                overwrite=args.overwrite,
                delimiter=args.delimiter,
            )
            if args.as_json:
                _print_json(result.to_dict())
            else:
                print(_format_conversion_text(result))
            return EXIT_OK

        if args.command == "batch":
            report = engine.batch_convert(
                args.source_dir,
                args.target_dir,
                args.target_format,
                source_format=args.source_format,
                glob_pattern=args.glob_pattern,
                recursive=args.recursive,
                overwrite=args.overwrite,
                dry_run=args.dry_run,
                infer_types=args.infer_types,
                target_encoding=args.encoding,
                delimiter=args.delimiter,
            )
            if args.as_json:
                _print_json(report.to_dict())
            else:
                print(_format_batch_text(report))
            return EXIT_OK if report.failed == 0 else EXIT_ERROR

        if args.command == "roundtrip":
            report = engine.validate_roundtrip(
                args.source,
                args.target_format,
                source_format=args.source_format,
                encoding=args.encoding,
                infer_types=args.infer_types,
                delimiter=args.delimiter,
            )
            if args.as_json:
                _print_json(report.to_dict())
            else:
                print(_format_roundtrip_text(report))
            passed = report.is_lossless if args.strict_types else report.lossless_values
            return EXIT_OK if passed else EXIT_ROUNDTRIP_MISMATCH

        return EXIT_ERROR

    except SandboxViolationError as exc:
        if getattr(args, "as_json", False):
            _print_json({"error": "SandboxViolationError", "message": str(exc)})
        else:
            print(f"Sandbox error: {exc}", file=sys.stderr)
        return EXIT_SANDBOX
    except (FileConvError, FileNotFoundError, OSError) as exc:
        if getattr(args, "as_json", False):
            _print_json({"error": type(exc).__name__, "message": str(exc)})
        else:
            print(f"Error: {exc}", file=sys.stderr)
        return EXIT_ERROR


if __name__ == "__main__":
    raise SystemExit(main())
