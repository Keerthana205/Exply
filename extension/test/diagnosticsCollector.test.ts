import { describe, expect, it } from "vitest";
import {
  extractLineExcerpt,
  extractLineFromErrorText,
  sanitizeDiagnosticMessage,
} from "../src/context/diagnosticsCollector";

describe("diagnosticsCollector", () => {
  it("extracts last traceback line number", () => {
    const tb =
      'Traceback (most recent call last):\n  File "a.py", line 2\n  File "b.py", line 18\nRecursionError: max depth';
    expect(extractLineFromErrorText(tb)).toBe(18);
  });

  it("prefers user-code frame over stdlib and site-packages frames", () => {
    const tb =
      'Traceback (most recent call last):\n' +
      '  File "C:\\Users\\dev\\asyncio_demo.py", line 11, in run\n' +
      '  File "C:\\Python313\\Lib\\json\\decoder.py", line 355, in raw_decode\n' +
      '  File "/app/.venv/lib/python3.12/site-packages/httpx/_models.py", line 90\n' +
      'ValueError: bad json';
    expect(extractLineFromErrorText(tb)).toBe(11);
  });

  it("extracts 15 lines either side of target line", () => {
    const lines = Array.from({ length: 50 }, (_, i) => `line_${i + 1}`);
    const result = extractLineExcerpt(lines.join("\n"), 25);
    expect(result.excerptStartLine).toBe(10);
    const extracted = result.codeExcerpt.split("\n");
    expect(extracted[0]).toBe("line_10");
    expect(extracted[extracted.length - 1]).toBe("line_40");
  });

  it("strips file:/// URIs from diagnostic messages down to filename", () => {
    const raw =
      "SyntaxError: '(' was never closed (file:///c%3A/Users/devan/Keerthana/VS%20CODING/sample.py, line 4)";
    expect(sanitizeDiagnosticMessage(raw)).toBe(
      "SyntaxError: '(' was never closed (sample.py, line 4)"
    );
  });
});
