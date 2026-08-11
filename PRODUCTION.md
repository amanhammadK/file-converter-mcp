# file-converter-mcp

MCP server for file format conversion (JSON, CSV, YAML)

## Quick Start

```bash
npm install
cp .env.example .env
# Edit .env with your credentials
npm run dev
```


## Tools

- **convert** — Convert data between JSON, CSV, and YAML formats

## Docker

```bash
docker build -t file-converter-mcp .
docker run -p 8080:8080 --env-file .env file-converter-mcp
```

## Health Check

```bash
curl http://localhost:8080/health
```

## API

Connect via MCP protocol:
- **SSE endpoint:** `http://localhost:8080/sse`
- **Message endpoint:** `http://localhost:8080/message`

## License

MIT
