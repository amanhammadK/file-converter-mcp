"""End-to-end tests for CLI subcommands and stdio JSON-RPC 2.0 MCP server."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
from pathlib import Path

from fileconv_mcp.cli import (
    EXIT_ERROR,
    EXIT_OK,
    EXIT_ROUNDTRIP_MISMATCH,
    EXIT_SANDBOX,
    main,
)
from fileconv_mcp.engine import ConverterEngine
from fileconv_mcp.mcp_server import (
    INVALID_PARAMS,
    INVALID_REQUEST,
    METHOD_NOT_FOUND,
    PARSE_ERROR,
    MCPServer,
)
from fileconv_mcp.sandbox import PathSandbox


def test_cli_subcommands_and_exit_codes(tmp_path: Path, capsys) -> None:
    (tmp_path / "items.csv").write_text("id,name,price\n1,Pen,1.5\n2,Book,12.0\n", encoding="utf-8")

    assert main(["formats", "--json"]) == EXIT_OK
    fmt_out = json.loads(capsys.readouterr().out)
    assert len(fmt_out["formats"]) == 7

    assert main(["sniff", "items.csv", "--root", str(tmp_path), "--json"]) == EXIT_OK
    sniff_out = json.loads(capsys.readouterr().out)
    assert sniff_out["format"] == "csv"
    assert sniff_out["row_count"] == 2

    assert (
        main(
            [
                "preview",
                "items.csv",
                "--to",
                "json",
                "--root",
                str(tmp_path),
                "--infer-types",
                "--json",
            ]
        )
        == EXIT_OK
    )
    prev_out = json.loads(capsys.readouterr().out)
    assert prev_out["dry_run"] is True
    assert json.loads(prev_out["preview_text"])[0]["price"] == 1.5

    assert (
        main(
            [
                "convert",
                "items.csv",
                "items.json",
                "--root",
                str(tmp_path),
                "--infer-types",
                "--json",
            ]
        )
        == EXIT_OK
    )
    conv_out = json.loads(capsys.readouterr().out)
    assert conv_out["bytes_written"] > 0

    # Round-trip JSON -> CSV passes default value check (0) but fails --strict-types (4).
    assert main(["roundtrip", "items.json", "--to", "csv", "--root", str(tmp_path)]) == EXIT_OK
    capsys.readouterr()
    assert (
        main(
            [
                "roundtrip",
                "items.json",
                "--to",
                "csv",
                "--root",
                str(tmp_path),
                "--strict-types",
                "--json",
            ]
        )
        == EXIT_ROUNDTRIP_MISMATCH
    )
    rt_out = json.loads(capsys.readouterr().out)
    assert rt_out["lossless_values"] is True
    assert rt_out["lossless_types"] is False

    # Sandbox escape returns EXIT_SANDBOX (3).
    assert main(["sniff", "../outside.csv", "--root", str(tmp_path), "--json"]) == EXIT_SANDBOX
    err_out = json.loads(capsys.readouterr().out)
    assert err_out["error"] == "SandboxViolationError"

    # Missing file inside sandbox returns EXIT_ERROR (1).
    assert main(["sniff", "missing.csv", "--root", str(tmp_path)]) == EXIT_ERROR
    capsys.readouterr()


def test_mcp_protocol_in_process_roundtrip(tmp_path: Path) -> None:
    (tmp_path / "data.csv").write_text(
        "id,name,active\n1,Alice,true\n2,Bob,false\n", encoding="utf-8"
    )

    server = MCPServer(ConverterEngine(PathSandbox(tmp_path)))

    requests = [
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {"protocolVersion": "2024-11-05"},
        },
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "ping"},
        {"jsonrpc": "2.0", "id": 3, "method": "tools/list"},
        {
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {"name": "sniff_schema", "arguments": {"path": "data.csv"}},
        },
        {
            "jsonrpc": "2.0",
            "id": 5,
            "method": "tools/call",
            "params": {
                "name": "convert_preview",
                "arguments": {
                    "source_path": "data.csv",
                    "target_format": "json",
                    "infer_types": True,
                },
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 6,
            "method": "tools/call",
            "params": {
                "name": "convert_file",
                "arguments": {
                    "source_path": "data.csv",
                    "target_path": "out/data.md",
                },
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 7,
            "method": "tools/call",
            "params": {
                "name": "validate_roundtrip",
                "arguments": {"source_path": "data.csv", "target_format": "tsv"},
            },
        },
    ]

    in_buf = io.StringIO("\n".join(json.dumps(req) for req in requests) + "\n")
    out_buf = io.StringIO()
    server.serve(stdin=in_buf, stdout=out_buf)

    responses = [json.loads(line) for line in out_buf.getvalue().splitlines() if line.strip()]
    # Notification must produce no response: 8 inputs -> 7 responses.
    assert len(responses) == 7
    assert server.initialized is True

    # initialize
    assert responses[0]["id"] == 1
    assert responses[0]["result"]["protocolVersion"] == "2024-11-05"
    assert responses[0]["result"]["serverInfo"]["name"] == "file-converter-mcp"

    # ping
    assert responses[1] == {"jsonrpc": "2.0", "id": 2, "result": {}}

    # tools/list + annotations
    tools = {t["name"]: t for t in responses[2]["result"]["tools"]}
    assert set(tools) == {
        "list_formats",
        "sniff_schema",
        "convert_preview",
        "convert_file",
        "convert_batch",
        "validate_roundtrip",
    }
    assert tools["convert_preview"]["annotations"]["readOnlyHint"] is True
    assert tools["convert_preview"]["annotations"]["destructiveHint"] is False
    assert tools["convert_file"]["annotations"]["readOnlyHint"] is False
    assert tools["convert_file"]["annotations"]["destructiveHint"] is True

    # sniff_schema
    sniff_payload = json.loads(responses[3]["result"]["content"][0]["text"])
    assert responses[3]["result"]["isError"] is False
    assert sniff_payload["row_count"] == 2

    # convert_preview
    prev_payload = json.loads(responses[4]["result"]["content"][0]["text"])
    assert prev_payload["dry_run"] is True
    assert json.loads(prev_payload["preview_text"])[0] == {"id": 1, "name": "Alice", "active": True}

    # convert_file wrote inside sandbox
    conv_payload = json.loads(responses[5]["result"]["content"][0]["text"])
    assert conv_payload["target_path"] == "out/data.md"
    assert (tmp_path / "out" / "data.md").exists()

    # validate_roundtrip
    rt_payload = json.loads(responses[6]["result"]["content"][0]["text"])
    assert rt_payload["lossless_values"] is True
    assert rt_payload["lossless_types"] is True


def test_mcp_protocol_error_handling_and_sandbox_block(tmp_path: Path) -> None:
    server = MCPServer(ConverterEngine(PathSandbox(tmp_path)))

    # Malformed JSON -> -32700
    parse_err = json.loads(server.handle_line("{broken") or "{}")
    assert parse_err["error"]["code"] == PARSE_ERROR

    # Bad jsonrpc version -> -32600
    inv_req = server.handle_request({"jsonrpc": "1.0", "id": 1, "method": "ping"})
    assert inv_req is not None and inv_req["error"]["code"] == INVALID_REQUEST

    # Unknown method -> -32601
    not_found = server.handle_request({"jsonrpc": "2.0", "id": 2, "method": "resources/list"})
    assert not_found is not None and not_found["error"]["code"] == METHOD_NOT_FOUND

    # Unknown tool -> -32602
    bad_tool = server.handle_request(
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "nope", "arguments": {}},
        }
    )
    assert bad_tool is not None and bad_tool["error"]["code"] == INVALID_PARAMS

    # Missing required argument -> -32602
    missing_arg = server.handle_request(
        {
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {"name": "convert_preview", "arguments": {"source_path": "x.csv"}},
        }
    )
    assert missing_arg is not None and missing_arg["error"]["code"] == INVALID_PARAMS

    # Path escape inside tools/call returns tool isError=True (not unhandled crash).
    escape_resp = server.handle_request(
        {
            "jsonrpc": "2.0",
            "id": 5,
            "method": "tools/call",
            "params": {"name": "sniff_schema", "arguments": {"path": "../../etc/passwd"}},
        }
    )
    assert escape_resp is not None
    assert escape_resp["result"]["isError"] is True
    err_body = json.loads(escape_resp["result"]["content"][0]["text"])
    assert err_body["error"] == "SandboxViolationError"


def test_mcp_server_stdio_subprocess_end_to_end(tmp_path: Path) -> None:
    (tmp_path / "sample.tsv").write_text("k\tv\na\t1\nb\t2\n", encoding="utf-8")

    src_dir = str(Path(__file__).resolve().parents[1] / "src")
    env = dict(os.environ)
    env["PYTHONPATH"] = src_dir + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")

    messages = (
        "\n".join(
            [
                json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": "initialize",
                        "params": {"protocolVersion": "2024-11-05"},
                    }
                ),
                json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
                json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": 2,
                        "method": "tools/call",
                        "params": {"name": "list_formats", "arguments": {}},
                    }
                ),
                json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": 3,
                        "method": "tools/call",
                        "params": {
                            "name": "convert_batch",
                            "arguments": {
                                "source_dir": ".",
                                "target_dir": "converted",
                                "target_format": "jsonl",
                                "glob_pattern": "*.tsv",
                            },
                        },
                    }
                ),
            ]
        )
        + "\n"
    )

    proc = subprocess.run(
        [sys.executable, "-m", "fileconv_mcp", "serve", "--root", str(tmp_path)],
        input=messages,
        text=True,
        capture_output=True,
        env=env,
        timeout=15,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    lines = [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]
    assert len(lines) == 3
    assert lines[0]["id"] == 1
    assert lines[1]["id"] == 2
    batch_payload = json.loads(lines[2]["result"]["content"][0]["text"])
    assert batch_payload["converted"] == 1
    assert (tmp_path / "converted" / "sample.jsonl").exists()
