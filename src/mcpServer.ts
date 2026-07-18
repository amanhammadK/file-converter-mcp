import { Server } from "@modelcontextprotocol/sdk/server/index.js";
import { z } from "zod";
import { convert, detect, listFormats } from "./tools/converter.js";

export const server = new Server(
  { name: "file-converter-mcp", version: "1.0.0" },
  { capabilities: { tools: {} } }
);

server.setRequestHandler("list_tools", async () => ({
  tools: [
    {
      name: "convert",
      description: "Convert data between JSON, CSV, TSV, and YAML",
      inputSchema: {
        type: "object",
        properties: {
          input: { type: "string", description: "Input data as string" },
          targetFormat: { type: "string", enum: ["json","csv","tsv","yaml"] },
          delimiter: { type: "string", default: "," },
          pretty: { type: "boolean", default: false },
        },
        required: ["input", "targetFormat"],
      },
    },
    {
      name: "detect",
      description: "Detect the format of input data",
      inputSchema: {
        type: "object",
        properties: { input: { type: "string" } },
        required: ["input"],
      },
    },
    {
      name: "list_formats",
      description: "List supported data formats",
      inputSchema: { type: "object", properties: {} },
    },
  ],
}));

server.setRequestHandler("call_tool", async (request) => {
  const { name, arguments: args } = request.params;
  switch (name) {
    case "convert":
      return { content: [{ type: "text", text: JSON.stringify(await convert(args.input, args.targetFormat, { delimiter: args.delimiter, pretty: args.pretty }), null, 2) }] };
    case "detect":
      return { content: [{ type: "text", text: JSON.stringify(await detect(args.input), null, 2) }] };
    case "list_formats":
      return { content: [{ type: "text", text: JSON.stringify(await listFormats(), null, 2) }] };
    default:
      throw new Error("Unknown tool");
  }
});
