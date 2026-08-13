import { parse } from "csv-parse/sync";
import { stringify } from "csv-stringify/sync";
import yaml from "js-yaml";

export type FormatType = "json" | "csv" | "yaml" | "tsv";

export interface ConversionResult {
  output: string; format: FormatType; originalFormat: FormatType; rowCount?: number;
}

export interface FormatInfo {
  name: string; extensions: string[]; description: string; lossless: boolean;
  maxComplexity: string; typicalUse: string;
}

const FORMAT_REGISTRY: FormatInfo[] = [
  { name: "json", extensions: [".json"], description: "JavaScript Object Notation - hierarchical data", lossless: true, maxComplexity: "high", typicalUse: "APIs, configuration, data exchange" },
  { name: "csv", extensions: [".csv"], description: "Comma-Separated Values - tabular data", lossless: false, maxComplexity: "low", typicalUse: "Spreadsheets, data imports, flat data" },
  { name: "tsv", extensions: [".tsv"], description: "Tab-Separated Values - tabular data with tabs", lossless: false, maxComplexity: "low", typicalUse: "Tabular data with commas in values" },
  { name: "yaml", extensions: [".yaml", ".yml"], description: "YAML - human-readable data serialization", lossless: true, maxComplexity: "medium", typicalUse: "Configuration files, documentation" },
];

export async function convert(
  input: string, targetFormat: FormatType, options?: { delimiter?: string; pretty?: boolean }
): Promise<ConversionResult> {
  const sourceFormat = detectFormat(input);
  const delimiter = options?.delimiter || ",";
  const pretty = options?.pretty || false;

  if (sourceFormat === targetFormat) throw new Error(`Input is already in ${targetFormat} format`);

  let data: any;
  switch (sourceFormat) {
    case "json": data = parseJson(input); break;
    case "csv": data = parseCsv(input, delimiter); break;
    case "tsv": data = parseCsv(input, "\t"); break;
    case "yaml": data = parseYaml(input); break;
  }

  let output: string;
  switch (targetFormat) {
    case "json": output = JSON.stringify(data, null, pretty ? 2 : undefined); break;
    case "csv": output = stringifyJsonAsCsv(data, ","); break;
    case "tsv": output = stringifyJsonAsCsv(data, "\t"); break;
    case "yaml": output = yaml.dump(data, { indent: pretty ? 2 : 0 }); break;
  }

  const rowCount = Array.isArray(data) ? data.length : 1;
  return { output, format: targetFormat, originalFormat: sourceFormat, rowCount };
}

export async function detect(input: string): Promise<FormatType> {
  return detectFormat(input);
}

function detectFormat(input: string): FormatType {
  const trimmed = input.trim();
  if (!trimmed) throw new Error("Empty input");

  if (trimmed.startsWith("{") || trimmed.startsWith("[")) {
    try { JSON.parse(trimmed); return "json"; } catch {}
  }

  const lines = trimmed.split("\n");
  if (lines.length > 1) {
    const firstLine = lines[0];
    const commaCount = (firstLine.match(/,/g) || []).length;
    const tabCount = (firstLine.match(/\t/g) || []).length;

    if (tabCount >= 1 && tabCount > commaCount) return "tsv";
    if (commaCount >= 1 && commaCount <= 50) return "csv";
  }

  try { yaml.load(trimmed); return "yaml"; } catch {}

  throw new Error("Unable to detect format. Supported: JSON, CSV, TSV, YAML");
}

function parseJson(input: string): any {
  try { return JSON.parse(input); }
  catch (e: any) { throw new Error(`Invalid JSON: ${e.message}`); }
}

function parseCsv(input: string, delimiter: string): any[] {
  try {
    return parse(input, { columns: true, skip_empty_lines: true, delimiter, trim: true });
  } catch (e: any) { throw new Error(`Invalid CSV: ${e.message}`); }
}

function parseYaml(input: string): any {
  try { return yaml.load(input); }
  catch (e: any) { throw new Error(`Invalid YAML: ${e.message}`); }
}

function stringifyJsonAsCsv(data: any, delimiter: string): string {
  const arr = Array.isArray(data) ? data : [data];
  if (arr.length === 0) return "";

  const headers = [...new Set(arr.flatMap(obj => Object.keys(obj || {})))];
  const rows = [headers.join(delimiter)];
  for (const obj of arr) {
    rows.push(headers.map(h => {
      const val = obj?.[h];
      if (val === null || val === undefined) return "";
      const str = String(val);
      if (str.includes(delimiter) || str.includes('"') || str.includes("\n")) {
        return `"${str.replace(/"/g, '""')}"`;
      }
      return str;
    }).join(delimiter));
  }
  return rows.join("\n");
}

export async function listFormats(): Promise<FormatType[]> {
  return ["json", "csv", "yaml", "tsv"];
}

export function validateConversion(sourceFormat: FormatType, targetFormat: FormatType): {
  possible: boolean; qualityLoss: string[]; warnings: string[];
} {
  const qualityLoss: string[] = [];
  const warnings: string[] = [];

  if (sourceFormat === targetFormat) return { possible: false, qualityLoss: [], warnings: ["Source and target formats are the same"] };

  const sourceInfo = FORMAT_REGISTRY.find(f => f.name === sourceFormat);
  const targetInfo = FORMAT_REGISTRY.find(f => f.name === targetFormat);

  if (!sourceInfo || !targetInfo) return { possible: false, qualityLoss: [], warnings: ["Unknown format"] };

  if (sourceInfo.lossless && !targetInfo.lossless) {
    qualityLoss.push(`${sourceFormat} supports nested data but ${targetFormat} is flat - hierarchical structure will be lost`);
  }

  if (sourceFormat === "json" && targetFormat === "csv") {
    warnings.push("Nested JSON objects will be flattened or serialized as strings");
    warnings.push("Arrays within objects may not convert cleanly");
  }

  if (sourceFormat === "csv" && targetFormat === "json") {
    warnings.push("All values will be strings unless explicitly typed");
  }

  if (targetFormat === "yaml") {
    warnings.push("YAML has limitations with certain special characters");
  }

  return { possible: true, qualityLoss, warnings };
}

export async function batchConvert(
  files: { name: string; content: string; targetFormat: FormatType }[]
): Promise<{ results: { name: string; result?: ConversionResult; error?: string }[]; summary: { total: number; succeeded: number; failed: number } }> {
  const results: { name: string; result?: ConversionResult; error?: string }[] = [];

  for (const file of files) {
    try {
      const result = await convert(file.content, file.targetFormat);
      results.push({ name: file.name, result });
    } catch (e: any) {
      results.push({ name: file.name, error: e.message });
    }
  }

  return {
    results,
    summary: { total: files.length, succeeded: results.filter(r => r.result).length, failed: results.filter(r => r.error).length },
  };
}

export async function compareFormats(input: string): Promise<{
  sourceFormat: FormatType;
  conversions: { format: FormatType; output: string; rowSize: number; byteSize: number; lossless: boolean; notes: string }[];
  recommendation: string;
}> {
  const sourceFormat = detectFormat(input);
  const conversions: { format: FormatType; output: string; rowSize: number; byteSize: number; lossless: boolean; notes: string }[] = [];

  for (const fmt of FORMAT_REGISTRY) {
    if (fmt.name === sourceFormat) continue;
    try {
      const result = await convert(input, fmt.name);
      const validation = validateConversion(sourceFormat, fmt.name);
      conversions.push({
        format: fmt.name, output: result.output.slice(0, 200) + (result.output.length > 200 ? "..." : ""),
        rowSize: result.rowCount || 0, byteSize: Buffer.byteLength(result.output),
        lossless: fmt.lossless, notes: validation.qualityLoss.concat(validation.warnings).join("; ") || "Clean conversion",
      });
    } catch {}
  }

  const recommendation = conversions.length > 0
    ? `Best format: ${conversions[0].format} (${conversions[0].lossless ? "lossless" : "may lose some structure"})`
    : "No suitable conversion found";

  return { sourceFormat, conversions, recommendation };
}
