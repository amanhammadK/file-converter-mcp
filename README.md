# file-converter-mcp

Sandboxed local structured-data converter MCP server and CLI across CSV, TSV, JSON, JSONL, Markdown pipe tables, INI, and flat XML.

Built with Python 3.10+ standard library only (zero third-party runtime dependencies). Every file operation is constrained to a canonical root directory jail (`--root`) with symlink and traversal rejection, deterministic encoding and line-ending normalization, schema sniffing, dry-run previewing, recursive batch conversion, and round-trip fidelity validation.

## Architecture

```
  MCP Client (stdio JSON-RPC 2.0)         CLI User (fileconv-mcp ...)
                 |                                     |
                 v                                     v
       +-------------------+                 +-------------------+
       |   mcp_server.py   |                 |      cli.py       |
       |  JSON-RPC 2.0     |                 |  argparse + exit  |
       |  Schema Validation|                 |  codes (0/1/3/4)  |
       +---------+---------+                 +---------+---------+
                 |                                     |
                 +------------------+------------------+
                                    |
                                    v
                       +-------------------------+
                       |        engine.py        |
                       |  sniff / preview /      |
                       |  convert / batch /      |
                       |  validate_roundtrip     |
                       +---+--------+--------+---+
                           |        |        |
             +-------------+        |        +--------------+
             v                      v                       v
     +---------------+      +---------------+      +-----------------+
     |  sandbox.py   |      |  encoding.py  |      |   formats.py    |
     | PathSandbox   |      | BOM + charset |      | CSV/TSV/JSON/   |
     | realpath jail |      | CRLF -> LF    |      | JSONL/MD/INI/XML|
     +---------------+      +---------------+      +--------+--------+
                                                            |
                                                            v
                                                   +-----------------+
                                                   |    schema.py    |
                                                   | Column inference|
                                                   | Type coercion   |
                                                   +-----------------+
```

## Installation

```bash
pip install git+https://github.com/amanhammadK/file-converter-mcp.git
```

For local development with tests and linting:

```bash
git clone https://github.com/amanhammadK/file-converter-mcp.git
cd file-converter-mcp
pip install -e ".[dev]"
```

## Supported Formats

| Format | Extensions | Typed Values | Nested Values | Notes |
| --- | --- | --- | --- | --- |
| `csv` | `.csv` | No | No | RFC 4180 style, configurable delimiter, duplicate/empty header recovery |
| `tsv` | `.tsv`, `.tab` | No | No | Tab-delimited tabular records |
| `json` | `.json` | Yes | Yes | Array of objects, single object, or wrapped record list |
| `jsonl` | `.jsonl`, `.ndjson` | Yes | Yes | Newline-delimited JSON objects with line-numbered parse errors |
| `markdown` | `.md`, `.markdown` | No | No | GitHub Flavored Markdown pipe tables with escaped pipes and `<br>` |
| `ini` | `.ini`, `.cfg`, `.conf` | No | No | Case-preserving sections mapped to records (`_section` column) |
| `xml` | `.xml` | No | No | Flat record XML with `@attr` support, `null="true"`, DOCTYPE/ENTITY rejection |

## CLI Usage Examples

### Inspect file encoding and schema

```bash
fileconv-mcp sniff data/users.csv --root ./workspace
```

```text
File:     data/users.csv
Format:   csv
Encoding: utf-8 (BOM stripped)
Newlines: crlf
Shape:    3 rows x 4 columns

Columns:
  NAME      TYPE    NULLS  UNIQUE  SAMPLES
  id        int         0       3  '1', '2', '3'
  zip_code  string      0       3  '00701', '02138', '10001'
  active    bool        0       2  'true', 'false'
  note      string      1       2  'verified', 'pending'
```

### Dry-run preview without writing files

```bash
fileconv-mcp preview data/users.csv --to json --infer-types --max-rows 2 --root ./workspace
```

```text
[DRY-RUN] data/users.csv (csv) -> json (2/3 rows)

[
  {
    "id": 1,
    "zip_code": "00701",
    "active": true,
    "note": "verified"
  },
  {
    "id": 2,
    "zip_code": "02138",
    "active": false,
    "note": null
  }
]
```

### Convert a single file

```bash
fileconv-mcp convert data/users.csv out/users.md --root ./workspace --overwrite
```

```text
Converted data/users.csv (csv) -> out/users.md (markdown)
Rows: 3 | Columns: 4 | Bytes: 248 | Encoding: utf-8 -> utf-8
```

### Validate round-trip fidelity

```bash
fileconv-mcp roundtrip out/users.json --to csv --strict-types --root ./workspace
```

```text
Round-trip: out/users.json (json -> csv -> json)
Status:     LOSSLESS VALUES (type coercion detected)
Rows:       3 -> 3
Columns:    4 -> 4
Type changes:
  - active: bool -> str (3 cells)
  - id: int -> str (3 cells)
  - note: null -> str (1 cells)
```

### Batch-convert a directory recursively

```bash
fileconv-mcp batch incoming exported --to jsonl --glob "*.csv" --recursive --root ./workspace
```

```text
[BATCH] incoming -> exported (target: jsonl)
Total: 4 | Converted: 4 | Skipped: 0 | Failed: 0
  [converted] incoming/2026/jan.csv -> exported/2026/jan.jsonl
  [converted] incoming/2026/feb.csv -> exported/2026/feb.jsonl
```

## MCP Server Mode (stdio JSON-RPC 2.0)

Start the sandboxed MCP server pinned to a specific directory:

```bash
fileconv-mcp serve --root /path/to/allowed/workspace
```

Example MCP client configuration:

```json
{
  "mcpServers": {
    "file-converter": {
      "command": "fileconv-mcp",
      "args": ["serve", "--root", "/path/to/allowed/workspace"]
    }
  }
}
```

### Exposed MCP Tools

| Tool | Read-Only | Destructive | Description |
| --- | --- | --- | --- |
| `list_formats` | Yes | No | Lists supported formats, extensions, capabilities, and sandbox root |
| `sniff_schema` | Yes | No | Detects format, encoding, BOM, line endings, and column types |
| `convert_preview` | Yes | No | Dry-run conversion returning preview text, schema, and warnings |
| `convert_file` | No | Yes | Atomically converts and writes a single file inside the sandbox |
| `convert_batch` | No | Yes | Converts matching directory files with optional recursion and `dry_run` |
| `validate_roundtrip` | Yes | No | Runs source -> target -> source in memory and reports value/type diffs |

Protocol support includes `initialize`, `notifications/initialized`, `notifications/cancelled`, `ping`, `tools/list`, and `tools/call`, with JSON Schema validation and standard JSON-RPC 2.0 error codes (`-32700`, `-32600`, `-32601`, `-32602`, `-32603`).

## CLI Reference

| Subcommand | Required Arguments | Key Flags |
| --- | --- | --- |
| `convert` | `source target` | `--from`, `--to`, `--root`, `--source-encoding`, `--encoding`, `--delimiter`, `--infer-types`, `--overwrite`, `--json` |
| `preview` | `source --to FMT` | `--from`, `--root`, `--encoding`, `--delimiter`, `--max-rows`, `--infer-types`, `--json` |
| `sniff` | `source` | `--from`, `--root`, `--encoding`, `--delimiter`, `--json` |
| `batch` | `source_dir target_dir --to FMT` | `--from`, `--root`, `--glob`, `--recursive`, `--overwrite`, `--dry-run`, `--infer-types`, `--encoding`, `--json` |
| `roundtrip` | `source --to FMT` | `--from`, `--root`, `--encoding`, `--delimiter`, `--infer-types`, `--strict-types`, `--json` |
| `formats` | none | `--json` |
| `serve` | none | `--root`, `--allow-overwrite` |

### Exit Codes

| Code | Meaning |
| --- | --- |
| `0` | Success (or lossless round-trip) |
| `1` | Operational, I/O, parse, or validation error |
| `2` | CLI argument usage error |
| `3` | Sandbox path-jail violation |
| `4` | Round-trip validation mismatch |

## Development and Testing

```bash
ruff format --check src tests
ruff check src tests
pytest -q
```

## License

MIT License. See [LICENSE](LICENSE).
