import { describe, it, expect } from "vitest";
import { convert, detect, listFormats } from "../src/tools/converter.js";

describe("file converter tools", () => {
  it("converts JSON to CSV", async () => {
    const res = await convert('[{"name":"Ada","role":"eng"}]', "csv");
    expect(res.format).toBe("csv");
    expect(res.output).toContain("name,role");
    expect(res.output).toContain("Ada,eng");
  });

  it("converts CSV to JSON", async () => {
    const res = await convert("name,role\nAda,eng", "json");
    expect(res.format).toBe("json");
    const parsed = JSON.parse(res.output);
    expect(parsed[0]).toEqual({ name: "Ada", role: "eng" });
  });

  it("detects JSON", async () => {
    expect(await detect('{"a":1}')).toBe("json");
  });

  it("detects CSV", async () => {
    expect(await detect("a,b\n1,2")).toBe("csv");
  });

  it("detects YAML", async () => {
    expect(await detect("name: Ada\nrole: eng")).toBe("yaml");
  });

  it("throws when source equals target", async () => {
    await expect(convert('{"a":1}', "json")).rejects.toThrow(/already/);
  });

  it("listFormats returns four formats", async () => {
    const res = await listFormats();
    expect(res).toHaveLength(4);
  });
});
