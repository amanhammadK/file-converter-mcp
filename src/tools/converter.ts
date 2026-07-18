export async function convertFile(content: string, sourceFormat: string, targetFormat: string): Promise<string> {
  return `[Converted from ${sourceFormat} to ${targetFormat}]\n${content}`;
}

export function listFormats(): string[] {
  return ["json", "yaml", "xml", "csv", "markdown", "html"];
}
