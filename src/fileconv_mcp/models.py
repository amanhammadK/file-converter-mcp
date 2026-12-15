"""Core data models, format enums, and custom exceptions for fileconv_mcp."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class FileConvError(Exception):
    """Base exception for all fileconv_mcp errors."""


class SandboxViolationError(FileConvError):
    """Raised when a path escapes or attempts to escape the configured root jail."""


class UnsupportedFormatError(FileConvError):
    """Raised when a requested or detected data format is not supported."""


class ParseError(FileConvError):
    """Raised when input content cannot be parsed according to its format."""


class ValidationError(FileConvError):
    """Raised when arguments or target constraints fail validation."""


class DataFormat(str, Enum):
    """Supported structured data formats."""

    CSV = "csv"
    TSV = "tsv"
    JSON = "json"
    JSONL = "jsonl"
    MARKDOWN = "markdown"
    INI = "ini"
    XML = "xml"

    @classmethod
    def parse(cls, value: str) -> DataFormat:
        """Resolve a format name or alias to a DataFormat enum value."""
        normalized = value.strip().lower().lstrip(".")
        if normalized in FORMAT_ALIASES:
            return FORMAT_ALIASES[normalized]
        try:
            return cls(normalized)
        except ValueError as exc:
            supported = ", ".join(fmt.value for fmt in cls)
            raise UnsupportedFormatError(
                f"Unsupported format '{value}'. Supported formats: {supported}"
            ) from exc


FORMAT_ALIASES: dict[str, DataFormat] = {
    "csv": DataFormat.CSV,
    "tsv": DataFormat.TSV,
    "tab": DataFormat.TSV,
    "json": DataFormat.JSON,
    "jsonl": DataFormat.JSONL,
    "ndjson": DataFormat.JSONL,
    "jsonlines": DataFormat.JSONL,
    "md": DataFormat.MARKDOWN,
    "markdown": DataFormat.MARKDOWN,
    "ini": DataFormat.INI,
    "cfg": DataFormat.INI,
    "conf": DataFormat.INI,
    "xml": DataFormat.XML,
}

FORMAT_DEFAULT_EXTENSIONS: dict[DataFormat, str] = {
    DataFormat.CSV: ".csv",
    DataFormat.TSV: ".tsv",
    DataFormat.JSON: ".json",
    DataFormat.JSONL: ".jsonl",
    DataFormat.MARKDOWN: ".md",
    DataFormat.INI: ".ini",
    DataFormat.XML: ".xml",
}

FORMAT_INFO: list[dict[str, Any]] = [
    {
        "format": DataFormat.CSV.value,
        "extensions": [".csv"],
        "typed_values": False,
        "supports_nested": False,
        "description": "Comma-separated values (RFC 4180 style with configurable delimiter)",
    },
    {
        "format": DataFormat.TSV.value,
        "extensions": [".tsv", ".tab"],
        "typed_values": False,
        "supports_nested": False,
        "description": "Tab-separated values",
    },
    {
        "format": DataFormat.JSON.value,
        "extensions": [".json"],
        "typed_values": True,
        "supports_nested": True,
        "description": "JSON array of objects (also reads single object or wrapped record list)",
    },
    {
        "format": DataFormat.JSONL.value,
        "extensions": [".jsonl", ".ndjson"],
        "typed_values": True,
        "supports_nested": True,
        "description": "Newline-delimited JSON objects (JSON Lines / NDJSON)",
    },
    {
        "format": DataFormat.MARKDOWN.value,
        "extensions": [".md", ".markdown"],
        "typed_values": False,
        "supports_nested": False,
        "description": "GitHub Flavored Markdown pipe table",
    },
    {
        "format": DataFormat.INI.value,
        "extensions": [".ini", ".cfg", ".conf"],
        "typed_values": False,
        "supports_nested": False,
        "description": "Sectioned INI configuration file (each section maps to one record)",
    },
    {
        "format": DataFormat.XML.value,
        "extensions": [".xml"],
        "typed_values": False,
        "supports_nested": False,
        "description": "Flat record-oriented XML (<records><record>...</record></records>)",
    },
]


@dataclass
class Dataset:
    """Canonical intermediate tabular/record representation."""

    columns: list[str]
    rows: list[dict[str, Any]]
    source_format: DataFormat | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def row_count(self) -> int:
        return len(self.rows)

    @property
    def column_count(self) -> int:
        return len(self.columns)


@dataclass
class ColumnSchema:
    """Inferred schema statistics for a single column."""

    name: str
    inferred_type: str
    nullable: bool
    null_count: int
    non_null_count: int
    unique_count: int
    sample_values: list[Any] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "inferred_type": self.inferred_type,
            "nullable": self.nullable,
            "null_count": self.null_count,
            "non_null_count": self.non_null_count,
            "unique_count": self.unique_count,
            "sample_values": self.sample_values,
        }


@dataclass
class SniffReport:
    """Schema and file-level inspection report."""

    path: str
    format: str
    encoding: str
    had_bom: bool
    line_ending: str
    row_count: int
    column_count: int
    columns: list[ColumnSchema]
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "format": self.format,
            "encoding": self.encoding,
            "had_bom": self.had_bom,
            "line_ending": self.line_ending,
            "row_count": self.row_count,
            "column_count": self.column_count,
            "columns": [col.to_dict() for col in self.columns],
            "warnings": list(self.warnings),
        }


@dataclass
class ConversionResult:
    """Summary of a single file conversion."""

    source_path: str
    target_path: str
    source_format: str
    target_format: str
    source_encoding: str
    target_encoding: str
    row_count: int
    column_count: int
    bytes_written: int
    warnings: list[str] = field(default_factory=list)
    dry_run: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_path": self.source_path,
            "target_path": self.target_path,
            "source_format": self.source_format,
            "target_format": self.target_format,
            "source_encoding": self.source_encoding,
            "target_encoding": self.target_encoding,
            "row_count": self.row_count,
            "column_count": self.column_count,
            "bytes_written": self.bytes_written,
            "warnings": list(self.warnings),
            "dry_run": self.dry_run,
        }


@dataclass
class RoundTripReport:
    """Result of validating a source -> target -> source round-trip conversion."""

    source_path: str
    source_format: str
    target_format: str
    lossless_values: bool
    lossless_types: bool
    source_rows: int
    roundtrip_rows: int
    source_columns: list[str]
    roundtrip_columns: list[str]
    missing_columns: list[str] = field(default_factory=list)
    extra_columns: list[str] = field(default_factory=list)
    type_changes: list[dict[str, Any]] = field(default_factory=list)
    cell_diffs: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def is_lossless(self) -> bool:
        return self.lossless_values and self.lossless_types

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_path": self.source_path,
            "source_format": self.source_format,
            "target_format": self.target_format,
            "lossless_values": self.lossless_values,
            "lossless_types": self.lossless_types,
            "source_rows": self.source_rows,
            "roundtrip_rows": self.roundtrip_rows,
            "source_columns": list(self.source_columns),
            "roundtrip_columns": list(self.roundtrip_columns),
            "missing_columns": list(self.missing_columns),
            "extra_columns": list(self.extra_columns),
            "type_changes": list(self.type_changes),
            "cell_diffs": list(self.cell_diffs),
            "warnings": list(self.warnings),
        }


@dataclass
class BatchItemResult:
    """Outcome of a single file in a batch conversion run."""

    source_path: str
    target_path: str | None
    status: str
    source_format: str | None = None
    target_format: str | None = None
    row_count: int = 0
    bytes_written: int = 0
    error: str | None = None
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_path": self.source_path,
            "target_path": self.target_path,
            "status": self.status,
            "source_format": self.source_format,
            "target_format": self.target_format,
            "row_count": self.row_count,
            "bytes_written": self.bytes_written,
            "error": self.error,
            "warnings": list(self.warnings),
        }


@dataclass
class BatchReport:
    """Aggregated result of a batch directory conversion."""

    source_dir: str
    target_dir: str
    target_format: str
    dry_run: bool
    total_files: int
    converted: int
    skipped: int
    failed: int
    items: list[BatchItemResult] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_dir": self.source_dir,
            "target_dir": self.target_dir,
            "target_format": self.target_format,
            "dry_run": self.dry_run,
            "total_files": self.total_files,
            "converted": self.converted,
            "skipped": self.skipped,
            "failed": self.failed,
            "items": [item.to_dict() for item in self.items],
        }
