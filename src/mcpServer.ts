import { Server } from "@modelcontextprotocol/sdk/server/index.js";
import { convertFile, listFormats } from "./tools/converter.js";

const server = new Server({ name: "file-converter-mcp", version: "1.0.0" }, { capabilities: { tools: {} } });
server.setRequestHandler("tools/list", async () => ({
  tools: [
    { name: "convert_file", description: "Convert a file between formats", inputSchema: { type: "object", properties: { content: { type: "string" }, sourceFormat: { type: "string" }, targetFormat: { type: "string" } }, required: ["content","sourceFormat","targetFormat"] } },
    { name: "list_formats", description: "List supported conversion formats", inputSchema: { type: "object", properties: {} } },
  ]
}));
server.setRequestHandler("tools/call", async (req) => {
  const { name, arguments: args } = req.params;
  if (name === "convert_file") return { content: [{ type: "text", text: await convertFile(args.content, args.sourceFormat, args.targetFormat) }] };
  if (name === "list_formats") return { content: [{ type: "text", text: JSON.stringify(listFormats()) }] };
  throw new Error(`Unknown tool: ${name}`);
});
export { server };
