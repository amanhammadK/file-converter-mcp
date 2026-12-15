"""Pure-stdlib stdio JSON-RPC 2.0 Model Context Protocol (MCP) server."""

from __future__ import annotations

import json
import sys
from collections.abc import Callable
from typing import Any, TextIO

from fileconv_mcp import __version__
from fileconv_mcp.engine import ConverterEngine
from fileconv_mcp.models import FORMAT_INFO, DataFormat, FileConvError

SUPPORTED_PROTOCOL_VERSIONS = ("2025-03-26", "2024-11-05")
DEFAULT_PROTOCOL_VERSION = "2024-11-05"

PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603

_FORMAT_ENUM = [fmt.value for fmt in DataFormat]


def _tool_definitions() -> list[dict[str, Any]]:
    return [
        {
            "name": "list_formats",
            "description": (
                "List supported structured data formats, file extensions, and "
                "type/nesting capabilities."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {},
                "additionalProperties": False,
            },
            "annotations": {
                "title": "List Supported Formats",
                "readOnlyHint": True,
                "destructiveHint": False,
                "idempotentHint": True,
                "openWorldHint": False,
            },
        },
        {
            "name": "sniff_schema",
            "description": (
                "Inspect a sandboxed file to detect its format, text encoding, BOM, "
                "line endings, row/column counts, and deterministic column types."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "File path inside the sandbox root.",
                    },
                    "source_format": {
                        "type": "string",
                        "enum": _FORMAT_ENUM,
                        "description": "Optional explicit input format override.",
                    },
                    "encoding": {
                        "type": "string",
                        "description": "Optional explicit input text encoding.",
                    },
                    "delimiter": {
                        "type": "string",
                        "description": "Optional single-character delimiter for CSV/TSV.",
                    },
                },
                "required": ["path"],
                "additionalProperties": False,
            },
            "annotations": {
                "title": "Sniff File Schema",
                "readOnlyHint": True,
                "destructiveHint": False,
                "idempotentHint": True,
                "openWorldHint": False,
            },
        },
        {
            "name": "convert_preview",
            "description": (
                "Dry-run conversion of a sandboxed structured-data file into a target "
                "format, returning rendered preview rows, inferred schema, and warnings "
                "without writing any files."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "source_path": {
                        "type": "string",
                        "description": "Source file path inside the sandbox root.",
                    },
                    "target_format": {
                        "type": "string",
                        "enum": _FORMAT_ENUM,
                        "description": "Target structured data format.",
                    },
                    "source_format": {
                        "type": "string",
                        "enum": _FORMAT_ENUM,
                        "description": "Optional explicit source format override.",
                    },
                    "encoding": {
                        "type": "string",
                        "description": "Optional source file encoding override.",
                    },
                    "max_rows": {
                        "type": "integer",
                        "minimum": 1,
                        "maximum": 500,
                        "default": 20,
                        "description": "Maximum number of rows to include in preview_text.",
                    },
                    "infer_types": {
                        "type": "boolean",
                        "default": False,
                        "description": "Coerce string columns to inferred bool/int/float types.",
                    },
                    "delimiter": {
                        "type": "string",
                        "description": "Optional single-character delimiter for CSV/TSV.",
                    },
                },
                "required": ["source_path", "target_format"],
                "additionalProperties": False,
            },
            "annotations": {
                "title": "Dry-Run Conversion Preview",
                "readOnlyHint": True,
                "destructiveHint": False,
                "idempotentHint": True,
                "openWorldHint": False,
            },
        },
        {
            "name": "convert_file",
            "description": (
                "Convert a structured-data file inside the sandbox root into another "
                "format and atomically write the output file inside the sandbox."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "source_path": {
                        "type": "string",
                        "description": "Source file path inside the sandbox root.",
                    },
                    "target_path": {
                        "type": "string",
                        "description": "Target output file path inside the sandbox root.",
                    },
                    "source_format": {
                        "type": "string",
                        "enum": _FORMAT_ENUM,
                        "description": "Optional explicit source format override.",
                    },
                    "target_format": {
                        "type": "string",
                        "enum": _FORMAT_ENUM,
                        "description": (
                            "Optional explicit target format "
                            "(inferred from target_path extension if omitted)."
                        ),
                    },
                    "source_encoding": {
                        "type": "string",
                        "description": "Optional input encoding override.",
                    },
                    "target_encoding": {
                        "type": "string",
                        "default": "utf-8",
                        "description": "Output text encoding (default: utf-8).",
                    },
                    "infer_types": {
                        "type": "boolean",
                        "default": False,
                        "description": "Coerce string columns to inferred scalar types.",
                    },
                    "overwrite": {
                        "type": "boolean",
                        "description": "Allow replacing an existing target file.",
                    },
                    "delimiter": {
                        "type": "string",
                        "description": "Optional single-character delimiter for CSV/TSV.",
                    },
                },
                "required": ["source_path", "target_path"],
                "additionalProperties": False,
            },
            "annotations": {
                "title": "Convert File",
                "readOnlyHint": False,
                "destructiveHint": True,
                "idempotentHint": True,
                "openWorldHint": False,
            },
        },
        {
            "name": "convert_batch",
            "description": (
                "Batch-convert matching structured-data files in a sandboxed directory "
                "to a target format and output directory, with optional dry-run preview."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "source_dir": {
                        "type": "string",
                        "description": "Source directory path inside the sandbox root.",
                    },
                    "target_dir": {
                        "type": "string",
                        "description": "Target directory path inside the sandbox root.",
                    },
                    "target_format": {
                        "type": "string",
                        "enum": _FORMAT_ENUM,
                        "description": "Target structured data format.",
                    },
                    "source_format": {
                        "type": "string",
                        "enum": _FORMAT_ENUM,
                        "description": "Optional explicit source format for all matched files.",
                    },
                    "glob_pattern": {
                        "type": "string",
                        "default": "*",
                        "description": "Glob pattern to select files (e.g. '*.csv').",
                    },
                    "recursive": {
                        "type": "boolean",
                        "default": False,
                        "description": "Recurse into subdirectories and preserve relative layout.",
                    },
                    "overwrite": {
                        "type": "boolean",
                        "description": "Allow overwriting existing target files.",
                    },
                    "dry_run": {
                        "type": "boolean",
                        "default": False,
                        "description": "Plan and validate conversions without writing files.",
                    },
                    "infer_types": {
                        "type": "boolean",
                        "default": False,
                        "description": "Coerce string columns to inferred scalar types.",
                    },
                    "target_encoding": {
                        "type": "string",
                        "default": "utf-8",
                        "description": "Output text encoding (default: utf-8).",
                    },
                },
                "required": ["source_dir", "target_dir", "target_format"],
                "additionalProperties": False,
            },
            "annotations": {
                "title": "Batch Convert Directory",
                "readOnlyHint": False,
                "destructiveHint": True,
                "idempotentHint": True,
                "openWorldHint": False,
            },
        },
        {
            "name": "validate_roundtrip",
            "description": (
                "Validate lossless round-trip fidelity by converting a sandboxed file "
                "to target_format and back to its original format, reporting structural, "
                "value, and type differences."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "source_path": {
                        "type": "string",
                        "description": "Source file path inside the sandbox root.",
                    },
                    "target_format": {
                        "type": "string",
                        "enum": _FORMAT_ENUM,
                        "description": "Intermediate format to test round-trip fidelity through.",
                    },
                    "source_format": {
                        "type": "string",
                        "enum": _FORMAT_ENUM,
                        "description": "Optional explicit source format override.",
                    },
                    "encoding": {
                        "type": "string",
                        "description": "Optional input encoding override.",
                    },
                    "infer_types": {
                        "type": "boolean",
                        "default": False,
                        "description": "Apply scalar type inference before round-tripping.",
                    },
                    "delimiter": {
                        "type": "string",
                        "description": "Optional single-character delimiter for CSV/TSV.",
                    },
                },
                "required": ["source_path", "target_format"],
                "additionalProperties": False,
            },
            "annotations": {
                "title": "Validate Lossless Round-Trip",
                "readOnlyHint": True,
                "destructiveHint": False,
                "idempotentHint": True,
                "openWorldHint": False,
            },
        },
    ]


def _validate_arguments(schema: dict[str, Any], arguments: dict[str, Any]) -> str | None:
    """Validate tool call arguments against its JSON Schema subset."""
    properties = schema.get("properties", {})
    required = schema.get("required", [])

    for req_key in required:
        if req_key not in arguments or arguments[req_key] is None:
            return f"Missing required parameter: '{req_key}'"

    if schema.get("additionalProperties") is False:
        unknown = [key for key in arguments if key not in properties]
        if unknown:
            return f"Unexpected parameter(s): {', '.join(sorted(unknown))}"

    for key, val in arguments.items():
        if val is None:
            continue
        prop = properties.get(key)
        if not prop:
            continue
        expected = prop.get("type")
        if expected == "string" and not isinstance(val, str):
            return f"Parameter '{key}' must be a string."
        if expected == "boolean" and not isinstance(val, bool):
            return f"Parameter '{key}' must be a boolean."
        if expected == "integer" and (isinstance(val, bool) or not isinstance(val, int)):
            return f"Parameter '{key}' must be an integer."
        if expected == "integer":
            if "minimum" in prop and val < prop["minimum"]:
                return f"Parameter '{key}' must be >= {prop['minimum']}."
            if "maximum" in prop and val > prop["maximum"]:
                return f"Parameter '{key}' must be <= {prop['maximum']}."
        if "enum" in prop and val not in prop["enum"]:
            allowed = ", ".join(str(x) for x in prop["enum"])
            return f"Parameter '{key}' must be one of: {allowed}"

    return None


class MCPServer:
    """Stateful JSON-RPC 2.0 stdio MCP server backed by ConverterEngine."""

    def __init__(self, engine: ConverterEngine) -> None:
        self.engine = engine
        self.initialized = False
        self.protocol_version = DEFAULT_PROTOCOL_VERSION
        self._tools = _tool_definitions()
        self._tools_by_name = {tool["name"]: tool for tool in self._tools}
        self._dispatch: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {
            "list_formats": self._tool_list_formats,
            "sniff_schema": self._tool_sniff_schema,
            "convert_preview": self._tool_convert_preview,
            "convert_file": self._tool_convert_file,
            "convert_batch": self._tool_convert_batch,
            "validate_roundtrip": self._tool_validate_roundtrip,
        }

    def _error_response(
        self,
        req_id: Any,
        code: int,
        message: str,
        data: Any = None,
    ) -> dict[str, Any]:
        err: dict[str, Any] = {"code": code, "message": message}
        if data is not None:
            err["data"] = data
        return {"jsonrpc": "2.0", "id": req_id, "error": err}

    def _ok_response(self, req_id: Any, result: dict[str, Any]) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": req_id, "result": result}

    def _tool_list_formats(self, _args: dict[str, Any]) -> dict[str, Any]:
        return {
            "sandbox_root": str(self.engine.sandbox.root),
            "formats": FORMAT_INFO,
        }

    def _tool_sniff_schema(self, args: dict[str, Any]) -> dict[str, Any]:
        report = self.engine.sniff_file(
            args["path"],
            source_format=args.get("source_format"),
            encoding=args.get("encoding"),
            delimiter=args.get("delimiter"),
        )
        return report.to_dict()

    def _tool_convert_preview(self, args: dict[str, Any]) -> dict[str, Any]:
        return self.engine.preview_conversion(
            args["source_path"],
            args["target_format"],
            source_format=args.get("source_format"),
            encoding=args.get("encoding"),
            max_rows=args.get("max_rows", 20),
            infer_types=args.get("infer_types", False),
            delimiter=args.get("delimiter"),
        )

    def _tool_convert_file(self, args: dict[str, Any]) -> dict[str, Any]:
        result = self.engine.convert_file(
            args["source_path"],
            args["target_path"],
            source_format=args.get("source_format"),
            target_format=args.get("target_format"),
            source_encoding=args.get("source_encoding"),
            target_encoding=args.get("target_encoding", "utf-8"),
            infer_types=args.get("infer_types", False),
            overwrite=args.get("overwrite"),
            delimiter=args.get("delimiter"),
        )
        return result.to_dict()

    def _tool_convert_batch(self, args: dict[str, Any]) -> dict[str, Any]:
        report = self.engine.batch_convert(
            args["source_dir"],
            args["target_dir"],
            args["target_format"],
            source_format=args.get("source_format"),
            glob_pattern=args.get("glob_pattern", "*"),
            recursive=args.get("recursive", False),
            overwrite=args.get("overwrite"),
            dry_run=args.get("dry_run", False),
            infer_types=args.get("infer_types", False),
            target_encoding=args.get("target_encoding", "utf-8"),
        )
        return report.to_dict()

    def _tool_validate_roundtrip(self, args: dict[str, Any]) -> dict[str, Any]:
        report = self.engine.validate_roundtrip(
            args["source_path"],
            args["target_format"],
            source_format=args.get("source_format"),
            encoding=args.get("encoding"),
            infer_types=args.get("infer_types", False),
            delimiter=args.get("delimiter"),
        )
        return report.to_dict()

    def handle_request(self, message: Any) -> dict[str, Any] | None:
        """Process a decoded JSON-RPC 2.0 message dict and return response or None."""
        if not isinstance(message, dict):
            return self._error_response(None, INVALID_REQUEST, "Request must be a JSON object.")

        if message.get("jsonrpc") != "2.0":
            return self._error_response(
                message.get("id"),
                INVALID_REQUEST,
                "Invalid Request: 'jsonrpc' must be '2.0'.",
            )

        method = message.get("method")
        if not isinstance(method, str) or not method:
            return self._error_response(
                message.get("id"),
                INVALID_REQUEST,
                "Invalid Request: 'method' must be a non-empty string.",
            )

        is_notification = "id" not in message
        req_id = message.get("id")
        params = message.get("params", {})

        if params is None:
            params = {}
        if not isinstance(params, dict):
            if is_notification:
                return None
            return self._error_response(
                req_id,
                INVALID_PARAMS,
                "Invalid params: 'params' must be a JSON object.",
            )

        # Notifications
        if method == "notifications/initialized":
            self.initialized = True
            return None if is_notification else self._ok_response(req_id, {})

        if method == "notifications/cancelled":
            return None if is_notification else self._ok_response(req_id, {})

        if is_notification:
            return None

        # Requests
        if method == "initialize":
            client_version = params.get("protocolVersion")
            if isinstance(client_version, str) and client_version in SUPPORTED_PROTOCOL_VERSIONS:
                self.protocol_version = client_version
            else:
                self.protocol_version = DEFAULT_PROTOCOL_VERSION
            return self._ok_response(
                req_id,
                {
                    "protocolVersion": self.protocol_version,
                    "capabilities": {
                        "tools": {"listChanged": False},
                    },
                    "serverInfo": {
                        "name": "file-converter-mcp",
                        "version": __version__,
                    },
                },
            )

        if method == "ping":
            return self._ok_response(req_id, {})

        if method == "tools/list":
            return self._ok_response(req_id, {"tools": self._tools})

        if method == "tools/call":
            tool_name = params.get("name")
            if not isinstance(tool_name, str) or not tool_name:
                return self._error_response(
                    req_id,
                    INVALID_PARAMS,
                    "Invalid params: 'name' must be a non-empty string.",
                )
            tool_def = self._tools_by_name.get(tool_name)
            if tool_def is None:
                return self._error_response(
                    req_id,
                    INVALID_PARAMS,
                    f"Unknown tool: '{tool_name}'.",
                )

            arguments = params.get("arguments", {})
            if arguments is None:
                arguments = {}
            if not isinstance(arguments, dict):
                return self._error_response(
                    req_id,
                    INVALID_PARAMS,
                    "Invalid params: 'arguments' must be a JSON object.",
                )

            validation_err = _validate_arguments(tool_def["inputSchema"], arguments)
            if validation_err is not None:
                return self._error_response(req_id, INVALID_PARAMS, validation_err)

            handler = self._dispatch[tool_name]
            try:
                payload = handler(arguments)
                return self._ok_response(
                    req_id,
                    {
                        "content": [
                            {
                                "type": "text",
                                "text": json.dumps(payload, indent=2, ensure_ascii=False),
                            }
                        ],
                        "isError": False,
                    },
                )
            except (FileConvError, FileNotFoundError, OSError) as exc:
                err_payload = {
                    "error": type(exc).__name__,
                    "message": str(exc),
                }
                return self._ok_response(
                    req_id,
                    {
                        "content": [
                            {
                                "type": "text",
                                "text": json.dumps(err_payload, indent=2, ensure_ascii=False),
                            }
                        ],
                        "isError": True,
                    },
                )
            except Exception as exc:
                return self._error_response(
                    req_id,
                    INTERNAL_ERROR,
                    f"Internal server error: {exc}",
                )

        return self._error_response(req_id, METHOD_NOT_FOUND, f"Method not found: '{method}'.")

    def handle_line(self, raw_line: str) -> str | None:
        """Parse one newline-delimited JSON-RPC frame and return response line or None."""
        stripped = raw_line.strip()
        if not stripped:
            return None
        try:
            decoded = json.loads(stripped)
        except json.JSONDecodeError as exc:
            resp = self._error_response(None, PARSE_ERROR, f"Parse error: {exc.msg}")
            return json.dumps(resp, ensure_ascii=False, separators=(",", ":"))

        response = self.handle_request(decoded)
        if response is None:
            return None
        return json.dumps(response, ensure_ascii=False, separators=(",", ":"))

    def serve(
        self,
        stdin: TextIO | None = None,
        stdout: TextIO | None = None,
    ) -> None:
        """Run the blocking stdio JSON-RPC 2.0 event loop until EOF."""
        in_stream = sys.stdin if stdin is None else stdin
        out_stream = sys.stdout if stdout is None else stdout

        for raw_line in in_stream:
            reply = self.handle_line(raw_line)
            if reply is not None:
                out_stream.write(reply + "\n")
                out_stream.flush()
