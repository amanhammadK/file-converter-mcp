import { parse } from "csv-parse/sync";
import { stringify } from "csv-stringify/sync";
import yaml from "js-yaml";

export type FormatType = "json" | "csv" | "yaml" | "tsv";

export interface ConversionResult {
  output: string;
  format: FormatType;
  originalFormat: FormatType;
  rowCount?: number;
}

export async function convert(
  input: string,
  targetFormat: FormatType,
  options?: { delimiter?: string; pretty?: boolean }
): Promise<ConversionResult> {
  const sourceFormat = detectFormat(input);
  const delimiter = options?.delimiter || ",";

  if (sourceFormat === targetFormat) {
    throw new Error(`Input is already in ${targetFormat} format`);
  }

  let data: any;

  switch (sourceFormat) {
    case "json":
      data = parseJson(input);
      break;
    case "csv":
    case "tsv":
      data = parseCsv(input, sourceFormat === "tsv" ? "\t" : delimiter);
      break;
    case "yaml":
      data = yaml.load(input);
      break;
  }

  let output: string;
  switch (targetFormat) {
    case "json":
      output = JSON.stringify(data, null, options?.pretty ? 2 : undefined);
      break;
    case "csv":
      output = stringify(Array.isArray(data) ? data : [data], { header: true, delimiter });
      break;
    case "tsv":
      output = stringify(Array.isArray(data) ? data : [data], { header: true, delimiter: "\t" });
      break;
    case "yaml":
      output = yaml.dump(data, { indent: options?.pretty ? 2 : 0 });
      break;
  }

  const rows = Array.isArray(data) ? data.length : 1;
  return { output, format: targetFormat, originalFormat: sourceFormat, rowCount: rows };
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
    const countComma = (firstLine.match(/,/g) || []).length;
    const countTab = (firstLine.match(/\t/g) || []).length;

    if (countTab > countComma && countTab >= 1) return "tsv";
    if (countComma >= 1 && countComma <= 50) return "csv";
  }

  try {
    yaml.load(trimmed);
    return "yaml";
  } catch {}

  throw new Error("Unable to detect format. Supported: JSON, CSV, TSV, YAML");
}

export async function listFormats(): Promise<FormatType[]> {
  return ["json", "csv", "tsv", "yaml"];
}

function parseJson(input: string): any {
  try {
    return JSON.parse(input);
  } catch (e: any) {
    throw new Error(`Invalid JSON: ${e.message}`);
  }
}

function parseCsv(input: string, delimiter: string): any[] {
  try {
    return parse(input, { columns: true, skip_empty_lines: true, delimiter });
  } catch (e: any) {
    throw new Error(`Invalid CSV: ${e.message}`);
  }
}
