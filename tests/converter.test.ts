import { describe, it, expect } from "vitest";
import { convertFile, listFormats } from "../src/tools/converter.js";

describe("File Converter", () => {
  it("should convert between formats", async () => {
    const result = await convertFile("hello", "text", "json");
    expect(result).toContain("hello");
    expect(result).toContain("json");
  });
  it("should list available formats", () => {
    const formats = listFormats();
    expect(formats).toContain("json");
    expect(formats).toContain("csv");
  });
});
