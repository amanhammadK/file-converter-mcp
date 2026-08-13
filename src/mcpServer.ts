import { Server } from "@modelcontextprotocol/sdk/server/index.js";
import { CallToolRequestSchema, ListToolsRequestSchema } from "@modelcontextprotocol/sdk/types.js";
import { convert, detect, listFormats, validateConversion, batchConvert, compareFormats } from "./tools/converter.js";

export const server = new Server(
  { name: "file-converter-mcp", version: "1.0.0" },
  { capabilities: { tools: {} } }
);

server.setRequestHandler(ListToolsRequestSchema, async () => ({
  tools: [
    {
      name: "convert",
      description: "Convert data between JSON, CSV, TSV, and YAML formats",
      inputSchema: {
        type: "object",
        properties: {
          input: { type: "string", description: "Input data as string" },
          targetFormat: { type: "string", enum: ["json", "csv", "tsv", "yaml"], description: "Target format" },
          delimiter: { type: "string", description: "CSV delimiter (default: comma)" },
          pretty: { type: "boolean", description: "Pretty-print output", default: false },
        },
        required: ["input", "targetFormat"],
      },
    },
    {
      name: "detect",
      description: "Detect the format of input data (JSON, CSV, TSV, YAML)",
      inputSchema: {
        type: "object",
        properties: { input: { type: "string", description: "Data to detect format of" } },
        required: ["input"],
      },
    },
    {
      name: "list_formats",
      description: "List supported data formats",
      inputSchema: { type: "object", properties: {} },
    },
    {
      name: "validate_conversion",
      description: "Check if a conversion is possible and estimate quality loss",
      inputSchema: {
        type: "object",
        properties: {
          sourceFormat: { type: "string", enum: ["json", "csv", "tsv", "yaml"] },
          targetFormat: { type: "string", enum: ["json", "csv", "tsv", "yaml"] },
        },
        required: ["sourceFormat", "targetFormat"],
      },
    },
    {
      name: "batch_convert",
      description: "Convert multiple files with progress tracking",
      inputSchema: {
        type: "object",
        properties: {
          files: {
            type: "array",
            items: {
              type: "object",
              properties: {
                name: { type: "string" },
                content: { type: "string" },
                targetFormat: { type: "string", enum: ["json", "csv", "tsv", "yaml"] },
              },
              required: ["name", "content", "targetFormat"],
            },
          },
        },
        required: ["files"],
      },
    },
    {
      name: "compare_formats",
      description: "Show what changes between formats with lossy vs lossless comparison",
      inputSchema: {
        type: "object",
        properties: { input: { type: "string", description: "Data to compare conversions for" } },
        required: ["input"],
      },
    },
  ],
}));

server.setRequestHandler(CallToolRequestSchema, async (request) => {
  const { name, arguments: args } = request.params;
  switch (name) {
    case "convert":
      return { content: [{ type: "text", text: JSON.stringify(await convert(args.input, args.targetFormat, { delimiter: args.delimiter, pretty: args.pretty }), null, 2) }] };
    case "detect":
      return { content: [{ type: "text", text: JSON.stringify({ format: await detect(args.input) }, null, 2) }] };
    case "list_formats":
      return { content: [{ type: "text", text: JSON.stringify(await listFormats(), null, 2) }] };
    case "validate_conversion":
      return { content: [{ type: "text", text: JSON.stringify(validateConversion(args.sourceFormat, args.targetFormat), null, 2) }] };
    case "batch_convert":
      return { content: [{ type: "text", text: JSON.stringify(await batchConvert(args.files), null, 2) }] };
    case "compare_formats":
      return { content: [{ type: "text", text: JSON.stringify(await compareFormats(args.input), null, 2) }] };
    default:
      throw new Error("Unknown tool");
  }
});
