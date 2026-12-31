import path from "node:path";

export interface SelectedCodeContext {
  code: string;
  startLine: number;
  endLine: number;
  fileName: string;
}

export interface SelectionCheckInput {
  languageId: string;
  isEmpty: boolean;
  text: string;
  startLine: number;
  endLine: number;
  fileName: string;
}

export type SelectionResult =
  | { ok: true; context: SelectedCodeContext }
  | { ok: false; code: "UNSUPPORTED" | "EMPTY" | "TOO_LARGE"; message: string };

export const MAX_SELECTION_CHARS = 8000;
export const MAX_SELECTION_LINES = 200;

export function validateSelection(input: SelectionCheckInput): SelectionResult {
  if (input.languageId !== "python") {
    return {
      ok: false,
      code: "UNSUPPORTED",
      message: "Exply supports Python files only.",
    };
  }
  if (input.isEmpty || input.text.trim().length === 0) {
    return {
      ok: false,
      code: "EMPTY",
      message: "Select Python code first, then run this command.",
    };
  }
  if (input.text.length > MAX_SELECTION_CHARS) {
    return {
      ok: false,
      code: "TOO_LARGE",
      message: `That selection is too long (max ${MAX_SELECTION_CHARS} characters). Try selecting a smaller part.`,
    };
  }
  const lineCount = input.text.split(/\r?\n/).length;
  if (lineCount > MAX_SELECTION_LINES) {
    return {
      ok: false,
      code: "TOO_LARGE",
      message: `That selection is too long (max ${MAX_SELECTION_LINES} lines). Try selecting fewer lines.`,
    };
  }
  return {
    ok: true,
    context: {
      code: input.text,
      startLine: input.startLine,
      endLine: input.endLine,
      fileName: path.basename(input.fileName) || "selection.py",
    },
  };
}
