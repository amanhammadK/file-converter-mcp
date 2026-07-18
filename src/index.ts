import express from "express";
import { SSEServerTransport } from "@modelcontextprotocol/sdk/server/sse.js";
import { server } from "./mcpServer.js";

const app = express();
const PORT = parseInt(process.env.PORT || "8080");
let transport: SSEServerTransport;

app.get("/sse", async (_req, res) => { transport = new SSEServerTransport("/message", res); await server.connect(transport); });
app.post("/message", async (req, res) => { if (transport) await transport.handlePostMessage(req, res); });
app.get("/health", (_req, res) => res.json({ status: "ok" }));
app.listen(PORT, () => console.log(`file-converter-mcp running on port ${PORT}`));
