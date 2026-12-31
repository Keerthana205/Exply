import { describe, expect, it } from "vitest";
import { validateSelection } from "../src/context/selectionCollector";

describe("validateSelection", () => {
  it("rejects empty selection (T-01)", () => {
    const res = validateSelection({
      languageId: "python",
      isEmpty: true,
      text: "",
      startLine: 1,
      endLine: 1,
      fileName: "/tmp/demo.py",
    });
    expect(res.ok).toBe(false);
    if (!res.ok) {
      expect(res.code).toBe("EMPTY");
    }
  });

  it("rejects non-Python files", () => {
    const res = validateSelection({
      languageId: "javascript",
      isEmpty: false,
      text: "const x = 1;",
      startLine: 1,
      endLine: 1,
      fileName: "index.js",
    });
    expect(res.ok).toBe(false);
    if (!res.ok) {
      expect(res.code).toBe("UNSUPPORTED");
    }
  });

  it("rejects selections over 200 lines", () => {
    const res = validateSelection({
      languageId: "python",
      isEmpty: false,
      text: Array(201).fill("x = 1").join("\n"),
      startLine: 1,
      endLine: 201,
      fileName: "big.py",
    });
    expect(res.ok).toBe(false);
    if (!res.ok) {
      expect(res.code).toBe("TOO_LARGE");
    }
  });

  it("returns basename only for valid Python selections", () => {
    const res = validateSelection({
      languageId: "python",
      isEmpty: false,
      text: "x = 1\nprint(x)",
      startLine: 3,
      endLine: 4,
      fileName: "/home/user/secret/demo.py",
    });
    expect(res.ok).toBe(true);
    if (res.ok) {
      expect(res.context.fileName).toBe("demo.py");
      expect(res.context.startLine).toBe(3);
      expect(res.context.endLine).toBe(4);
    }
  });
});
