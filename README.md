# File Converter MCP

A Model Context Protocol server for converting structured data between **JSON, CSV, TSV, and YAML** — using `csv-parse`, `csv-stringify`, and `js-yaml`.

## Why this exists

Agents constantly receive data in one format and need another. This server detects the input format and converts it losslessly, with proper schema handling for tabular data.

## Install

```bash
npm install
```

## Configure

```env
PORT=8080
```

No credentials required.

## Run

```bash
npm run build
npm start
```

SSE endpoint: `http://localhost:8080/sse`.

## Tools

| Tool | Purpose |
|------|---------|
| `convert` | Convert input string to a target format |
| `detect` | Detect the format of input data |
| `list_formats` | List supported formats |

## Example

```json
{
  "tool": "convert",
  "arguments": {
    "input": "[{\"name\":\"Ada\",\"role\":\"engineer\"}]",
    "targetFormat": "csv",
    "pretty": true
  }
}
```

## Notes

- CSV/TSV require an array of objects (records become rows, keys become headers).
- YAML dump is compact by default; pass `pretty` for indented output.
