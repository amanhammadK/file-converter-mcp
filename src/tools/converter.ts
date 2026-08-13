import { parse } from "csv-parse/sync";
import { stringify } from "csv-stringify/sync";
import yaml from "js-yaml";

export type FormatType = "json" | "csv" | "yaml" | "tsv" | "xml" | "toml";

export interface ConversionResult {
  output: string;
  format: FormatType;
  originalFormat: FormatType;
  rowCount?: number;
  metadata: ConversionMetadata;
}

export interface ConversionMetadata {
  detectedEncoding: string;
  inferredSchema: SchemaInfo | null;
  warnings: string[];
  processingTimeMs: number;
  inputSizeBytes: number;
  outputSizeBytes: number;
}

export interface SchemaInfo {
  fields: FieldInfo[];
  recordCount: number;
  nestedDepth: number;
  arrayFields: string[];
}

export interface FieldInfo {
  name: string;
  type: "string" | "number" | "boolean" | "array" | "object" | "null";
  nullable: boolean;
  uniqueValues: number;
  sampleValues: unknown[];
  minLength?: number;
  maxLength?: number;
  min?: number;
  max?: number;
  pattern?: string;
}

export interface TransformOptions {
  renameColumns?: Record<string, string>;
  filterRows?: RowFilter;
  selectColumns?: string[];
  dropColumns?: string[];
  aggregateBy?: AggregateOptions;
  sortBy?: SortOptions;
  limit?: number;
  offset?: number;
  deduplicate?: boolean;
  deduplicateBy?: string[];
  addTimestamp?: boolean;
  addRowIndex?: boolean;
  rowIndexColumn?: string;
}

export interface RowFilter {
  column: string;
  operator: "eq" | "neq" | "gt" | "gte" | "lt" | "lte" | "contains" | "startsWith" | "endsWith" | "regex" | "in" | "between";
  value: unknown;
  secondValue?: unknown;
}

export interface AggregateOptions {
  groupBy: string[];
  aggregates: AggregateField[];
}

export interface AggregateField {
  column: string;
  operation: "sum" | "avg" | "min" | "max" | "count" | "countDistinct" | "first" | "last" | "median";
  alias?: string;
}

export interface SortOptions {
  column: string;
  direction: "asc" | "desc";
}

export interface FormatInfo {
  name: string;
  extensions: string[];
  description: string;
  lossless: boolean;
  maxComplexity: string;
  typicalUse: string;
  supportsNesting: boolean;
  mimeType: string;
}

export const FORMAT_REGISTRY: FormatInfo[] = [
  { name: "json", extensions: [".json"], description: "JSON - lightweight data interchange", lossless: true, maxComplexity: "high", typicalUse: "APIs, configuration, data exchange", supportsNesting: true, mimeType: "application/json" },
  { name: "csv", extensions: [".csv"], description: "Comma-Separated Values - tabular data", lossless: false, maxComplexity: "low", typicalUse: "Spreadsheets, data imports, flat data", supportsNesting: false, mimeType: "text/csv" },
  { name: "tsv", extensions: [".tsv"], description: "Tab-Separated Values - tabular data with tabs", lossless: false, maxComplexity: "low", typicalUse: "Tabular data with commas in values", supportsNesting: false, mimeType: "text/tab-separated-values" },
  { name: "yaml", extensions: [".yaml", ".yml"], description: "YAML - human-readable data serialization", lossless: true, maxComplexity: "medium", typicalUse: "Configuration files, documentation", supportsNesting: true, mimeType: "text/yaml" },
  { name: "xml", extensions: [".xml"], description: "XML - extensible markup language", lossless: true, maxComplexity: "high", typicalUse: "Enterprise systems, SOAP APIs, documents", supportsNesting: true, mimeType: "application/xml" },
  { name: "toml", extensions: [".toml"], description: "Tom's Obvious Minimal Language", lossless: true, maxComplexity: "medium", typicalUse: "Configuration files (Cargo, etc.)", supportsNesting: true, mimeType: "application/toml" },
];

const MAGIC_BYTES: { signature: Buffer; format: FormatType; offset: number }[] = [
  { signature: Buffer.from([0x7b, 0x22]), format: "json", offset: 0 },
  { signature: Buffer.from([0x5b, 0x7b]), format: "json", offset: 0 },
  { signature: Buffer.from([0x5b, 0x22]), format: "json", offset: 0 },
  { signature: Buffer.from([0x3c, 0x3f, 0x78, 0x6d, 0x6c]), format: "xml", offset: 0 },
  { signature: Buffer.from([0x3c, 0x21, 0x44, 0x4f, 0x43, 0x54, 0x59, 0x50, 0x45]), format: "xml", offset: 0 },
  { signature: Buffer.from([0x25, 0x59, 0x41, 0x4d, 0x4c]), format: "yaml", offset: 0 },
  { signature: Buffer.from([0x2d, 0x2d, 0x2d]), format: "yaml", offset: 0 },
];

export async function convert(
  input: string,
  targetFormat: FormatType,
  options?: {
    delimiter?: string;
    pretty?: boolean;
    transforms?: TransformOptions;
  }
): Promise<ConversionResult> {
  const startTime = Date.now();
  const sourceFormat = detectFormat(input);
  const delimiter = options?.delimiter || ",";
  const pretty = options?.pretty || false;
  const transforms = options?.transforms;

  if (sourceFormat === targetFormat && !transforms) {
    throw new Error(`Input is already in ${targetFormat} format`);
  }

  let data: unknown;
  switch (sourceFormat) {
    case "json": data = parseJson(input); break;
    case "csv": data = parseCsv(input, delimiter); break;
    case "tsv": data = parseCsv(input, "\t"); break;
    case "yaml": data = parseYaml(input); break;
    default: throw new Error(`Unsupported source format: ${sourceFormat}`);
  }

  if (transforms) {
    data = applyTransforms(data, transforms);
  }

  let output: string;
  switch (targetFormat) {
    case "json": output = JSON.stringify(data, null, pretty ? 2 : undefined); break;
    case "csv": output = stringifyJsonAsCsv(data, ","); break;
    case "tsv": output = stringifyJsonAsCsv(data, "\t"); break;
    case "yaml": output = yaml.dump(data, { indent: pretty ? 2 : 0, lineWidth: -1 }); break;
    default: throw new Error(`Unsupported target format: ${targetFormat}`);
  }

  const rowCount = Array.isArray(data) ? data.length : 1;
  const inferredSchema = inferSchema(data);
  const processingTimeMs = Date.now() - startTime;

  return {
    output,
    format: targetFormat,
    originalFormat: sourceFormat,
    rowCount,
    metadata: {
      detectedEncoding: "utf-8",
      inferredSchema,
      warnings: [],
      processingTimeMs,
      inputSizeBytes: Buffer.byteLength(input),
      outputSizeBytes: Buffer.byteLength(output),
    },
  };
}

export async function detect(input: string): Promise<FormatType> {
  return detectFormat(input);
}

export function detectFormat(input: string): FormatType {
  const trimmed = input.trim();
  if (!trimmed) throw new Error("Empty input");

  const buf = Buffer.from(trimmed.slice(0, 512), "utf-8");
  for (const magic of MAGIC_BYTES) {
    if (buf.length >= magic.offset + magic.signature.length) {
      const slice = buf.slice(magic.offset, magic.offset + magic.signature.length);
      if (slice.equals(magic.signature)) return magic.format;
    }
  }

  if (trimmed.startsWith("{") || trimmed.startsWith("[")) {
    try { JSON.parse(trimmed); return "json"; } catch {}
  }

  if (trimmed.startsWith("---") || trimmed.startsWith("%YAML")) {
    try { yaml.load(trimmed); return "yaml"; } catch {}
  }

  const lines = trimmed.split("\n");
  if (lines.length > 1) {
    const firstLine = lines[0];
    const commaCount = (firstLine.match(/,/g) || []).length;
    const tabCount = (firstLine.match(/\t/g) || []).length;
    if (tabCount >= 1 && tabCount > commaCount) return "tsv";
    if (commaCount >= 1 && commaCount <= 50) return "csv";
  }

  if (trimmed.startsWith("<?xml") || trimmed.startsWith("<")) {
    return "xml";
  }

  throw new Error("Unable to detect format. Supported: JSON, CSV, TSV, YAML, XML");
}

function parseJson(input: string): unknown {
  try { return JSON.parse(input); } catch (e: any) { throw new Error(`Invalid JSON: ${e.message}`); }
}

function parseCsv(input: string, delimiter: string): unknown[] {
  try {
    return parse(input, { columns: true, skip_empty_lines: true, delimiter, trim: true }) as unknown[];
  } catch (e: any) { throw new Error(`Invalid CSV: ${e.message}`); }
}

function parseYaml(input: string): unknown {
  try { return yaml.load(input); } catch (e: any) { throw new Error(`Invalid YAML: ${e.message}`); }
}

function stringifyJsonAsCsv(data: unknown, delimiter: string): string {
  const arr = Array.isArray(data) ? data : [data];
  if (arr.length === 0) return "";

  const headers = [...new Set(arr.flatMap(obj => Object.keys(obj as object || {})))];
  const rows = [headers.join(delimiter)];
  for (const obj of arr) {
    rows.push(headers.map(h => {
      const val = (obj as any)?.[h];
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

export function inferSchema(data: unknown): SchemaInfo | null {
  if (data === null || data === undefined) return null;

  const arr = Array.isArray(data) ? data : [data];
  if (arr.length === 0) return null;

  const fields: FieldInfo[] = [];
  const allKeys = new Set<string>();
  arr.forEach(item => {
    if (item && typeof item === "object" && !Array.isArray(item)) {
      Object.keys(item).forEach(k => allKeys.add(k));
    }
  });

  let maxDepth = 0;
  const arrayFields: string[] = [];

  for (const key of allKeys) {
    const values = arr.map(item => (item as any)?.[key]).filter(v => v !== undefined && v !== null);
    const uniqueValues = new Set(values.map(v => JSON.stringify(v))).size;

    let type: FieldInfo["type"] = "string";
    let nullable = arr.some(item => (item as any)?.[key] === null || (item as any)?.[key] === undefined);

    if (values.length > 0) {
      const sample = values[0];
      if (typeof sample === "number") {
        type = "number";
      } else if (typeof sample === "boolean") {
        type = "boolean";
      } else if (Array.isArray(sample)) {
        type = "array";
        arrayFields.push(key);
      } else if (typeof sample === "object" && sample !== null) {
        type = "object";
        const depth = measureDepth(sample);
        if (depth > maxDepth) maxDepth = depth;
      }
    }

    const field: FieldInfo = {
      name: key,
      type,
      nullable,
      uniqueValues,
      sampleValues: values.slice(0, 5),
    };

    if (type === "string") {
      const lengths = values.map(v => String(v).length);
      field.minLength = Math.min(...lengths);
      field.maxLength = Math.max(...lengths);
    } else if (type === "number") {
      const nums = values.filter(v => typeof v === "number") as number[];
      field.min = Math.min(...nums);
      field.max = Math.max(...nums);
    }

    fields.push(field);
  }

  return {
    fields,
    recordCount: arr.length,
    nestedDepth: maxDepth,
    arrayFields,
  };
}

function measureDepth(obj: unknown, current = 0): number {
  if (typeof obj !== "object" || obj === null) return current;
  if (Array.isArray(obj)) {
    if (obj.length === 0) return current + 1;
    return Math.max(...obj.map(item => measureDepth(item, current + 1)));
  }
  const vals = Object.values(obj);
  if (vals.length === 0) return current + 1;
  return Math.max(...vals.map(v => measureDepth(v, current + 1)));
}

function applyTransforms(data: unknown, options: TransformOptions): unknown {
  let result = Array.isArray(data) ? [...data] : [data];

  if (options.selectColumns && options.selectColumns.length > 0) {
    result = result.map(row => {
      const picked: Record<string, unknown> = {};
      for (const col of options.selectColumns!) {
        if ((row as any)[col] !== undefined) picked[col] = (row as any)[col];
      }
      return picked;
    });
  }

  if (options.dropColumns && options.dropColumns.length > 0) {
    result = result.map(row => {
      const filtered: Record<string, unknown> = {};
      for (const key of Object.keys(row as object || {})) {
        if (!options.dropColumns!.includes(key)) filtered[key] = (row as any)[key];
      }
      return filtered;
    });
  }

  if (options.renameColumns) {
    result = result.map(row => {
      const renamed: Record<string, unknown> = {};
      for (const [key, val] of Object.entries(row as object || {})) {
        renamed[options.renameColumns![key] || key] = val;
      }
      return renamed;
    });
  }

  if (options.filterRows) {
    const f = options.filterRows;
    result = result.filter(row => {
      const val = (row as any)[f.column];
      switch (f.operator) {
        case "eq": return val === f.value;
        case "neq": return val !== f.value;
        case "gt": return val > f.value;
        case "gte": return val >= f.value;
        case "lt": return val < f.value;
        case "lte": return val <= f.value;
        case "contains": return String(val).includes(String(f.value));
        case "startsWith": return String(val).startsWith(String(f.value));
        case "endsWith": return String(val).endsWith(String(f.value));
        case "regex": return new RegExp(String(f.value)).test(String(val));
        case "in": return Array.isArray(f.value) && f.value.includes(val);
        case "between": return val >= f.value && val <= f.secondValue;
        default: return true;
      }
    });
  }

  if (options.sortBy) {
    const { column, direction } = options.sortBy;
    result.sort((a, b) => {
      const va = (a as any)[column];
      const vb = (b as any)[column];
      if (va === vb) return 0;
      if (va === null || va === undefined) return 1;
      if (vb === null || vb === undefined) return -1;
      const cmp = va < vb ? -1 : 1;
      return direction === "desc" ? -cmp : cmp;
    });
  }

  if (options.deduplicate) {
    const seen = new Set<string>();
    result = result.filter(row => {
      const key = options.deduplicateBy
        ? options.deduplicateBy.map(k => JSON.stringify((row as any)[k])).join("|")
        : JSON.stringify(row);
      if (seen.has(key)) return false;
      seen.add(key);
      return true;
    });
  }

  if (options.offset) result = result.slice(options.offset);
  if (options.limit) result = result.slice(0, options.limit);

  if (options.addRowIndex) {
    const colName = options.rowIndexColumn || "row_index";
    result = result.map((row, i) => ({ [colName]: i, ...(row as object) }));
  }

  if (options.addTimestamp) {
    result = result.map(row => ({ _timestamp: new Date().toISOString(), ...(row as object) }));
  }

  if (options.aggregateBy) {
    result = aggregateData(result, options.aggregateBy);
  }

  return result;
}

function aggregateData(rows: unknown[], options: AggregateOptions): unknown[] {
  const groups = new Map<string, unknown[]>();
  for (const row of rows) {
    const key = options.groupBy.map(k => JSON.stringify((row as any)[k])).join("||");
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key)!.push(row);
  }

  const result: unknown[] = [];
  for (const [key, groupRows] of groups) {
    const row: Record<string, unknown> = {};
    const keyParts = key.split("||");
    options.groupBy.forEach((k, i) => { row[k] = JSON.parse(keyParts[i]); });

    for (const agg of options.aggregates) {
      const alias = agg.alias || `${agg.operation}_${agg.column}`;
      const vals = groupRows.map(r => (r as any)[agg.column]);
      const nums = vals.filter(v => typeof v === "number");

      switch (agg.operation) {
        case "sum": row[alias] = nums.reduce((a, b) => a + b, 0); break;
        case "avg": row[alias] = nums.length ? nums.reduce((a, b) => a + b, 0) / nums.length : 0; break;
        case "min": row[alias] = nums.length ? Math.min(...nums) : null; break;
        case "max": row[alias] = nums.length ? Math.max(...nums) : null; break;
        case "count": row[alias] = groupRows.length; break;
        case "countDistinct": row[alias] = new Set(vals.map(v => JSON.stringify(v))).size; break;
        case "first": row[alias] = vals[0]; break;
        case "last": row[alias] = vals[vals.length - 1]; break;
        case "median": {
          const sorted = [...nums].sort((a, b) => a - b);
          const mid = Math.floor(sorted.length / 2);
          row[alias] = sorted.length % 2 ? sorted[mid] : (sorted[mid - 1] + sorted[mid]) / 2;
          break;
        }
      }
    }
    result.push(row);
  }
  return result;
}

export async function listFormats(): Promise<FormatInfo[]> {
  return FORMAT_REGISTRY;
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
      const result = await convert(input, fmt.name as FormatType);
      const validation = validateConversion(sourceFormat, fmt.name as FormatType);
      conversions.push({
        format: fmt.name as FormatType,
        output: result.output.slice(0, 200) + (result.output.length > 200 ? "..." : ""),
        rowSize: result.rowCount || 0,
        byteSize: Buffer.byteLength(result.output),
        lossless: fmt.lossless,
        notes: validation.qualityLoss.concat(validation.warnings).join("; ") || "Clean conversion",
      });
    } catch {}
  }

  const best = conversions.length > 0 ? conversions[0] : null;
  const recommendation = best
    ? `Best format: ${best.format} (${best.lossless ? "lossless" : "may lose some structure"})`
    : "No suitable conversion found";

  return { sourceFormat, conversions, recommendation };
}

export function validateConversion(sourceFormat: FormatType, targetFormat: FormatType): {
  possible: boolean;
  qualityLoss: string[];
  warnings: string[];
} {
  const qualityLoss: string[] = [];
  const warnings: string[] = [];

  if (sourceFormat === targetFormat) return { possible: false, qualityLoss: [], warnings: ["Source and target formats are the same"] };

  const sourceInfo = FORMAT_REGISTRY.find(f => f.name === sourceFormat);
  const targetInfo = FORMAT_REGISTRY.find(f => f.name === targetFormat);

  if (!sourceInfo || !targetInfo) return { possible: false, qualityLoss: [], warnings: ["Unknown format"] };

  if (sourceInfo.supportsNesting && !targetInfo.supportsNesting) {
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

export function parseAndAnalyze(input: string): {
  format: FormatType;
  schema: SchemaInfo | null;
  validationErrors: string[];
  suggestions: string[];
} {
  const format = detectFormat(input);
  let data: unknown;

  const validationErrors: string[] = [];
  const suggestions: string[] = [];

  try {
    switch (format) {
      case "json": data = parseJson(input); break;
      case "csv": data = parseCsv(input, ","); break;
      case "tsv": data = parseCsv(input, "\t"); break;
      case "yaml": data = parseYaml(input); break;
      default: data = null;
    }
  } catch (e: any) {
    validationErrors.push(e.message);
  }

  const schema = data ? inferSchema(data) : null;

  if (schema) {
    const nullableFields = schema.fields.filter(f => f.nullable);
    if (nullableFields.length > 0) {
      suggestions.push(`Consider handling nulls for fields: ${nullableFields.map(f => f.name).join(", ")}`);
    }

    const lowUnique = schema.fields.filter(f => f.type === "string" && f.uniqueValues < 3 && f.uniqueValues > 0);
    if (lowUnique.length > 0) {
      suggestions.push(`Fields with few unique values might be better as enums: ${lowUnique.map(f => f.name).join(", ")}`);
    }

    if (schema.nestedDepth > 3) {
      suggestions.push("Deeply nested data may benefit from denormalization");
    }
  }

  return { format, schema, validationErrors, suggestions };
}
