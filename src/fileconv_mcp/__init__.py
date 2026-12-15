"""Sandboxed local structured-data converter MCP server and CLI."""

from __future__ import annotations

__version__ = "0.1.0"

from fileconv_mcp.engine import ConverterEngine
from fileconv_mcp.models import (
    BatchItemResult,
    BatchReport,
    ColumnSchema,
    ConversionResult,
    DataFormat,
    Dataset,
    FileConvError,
    ParseError,
    RoundTripReport,
    SandboxViolationError,
    SniffReport,
    UnsupportedFormatError,
    ValidationError,
)
from fileconv_mcp.sandbox import PathSandbox

__all__ = [
    "__version__",
    "BatchItemResult",
    "BatchReport",
    "ColumnSchema",
    "ConversionResult",
    "ConverterEngine",
    "DataFormat",
    "Dataset",
    "FileConvError",
    "ParseError",
    "PathSandbox",
    "RoundTripReport",
    "SandboxViolationError",
    "SniffReport",
    "UnsupportedFormatError",
    "ValidationError",
]
