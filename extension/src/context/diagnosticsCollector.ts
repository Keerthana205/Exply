export interface ExcerptResult {
  codeExcerpt: string;
  excerptStartLine: number;
}

const CONTEXT_RADIUS = 15;

export function extractLineExcerpt(
  fullText: string,
  targetLine: number | null
): ExcerptResult {
  const lines = fullText.split(/\r?\n/);
  if (lines.length === 0) {
    return { codeExcerpt: "", excerptStartLine: 1 };
  }
  const safeLine =
    targetLine && targetLine >= 1 && targetLine <= lines.length
      ? targetLine
      : 1;
  const startIdx = Math.max(0, safeLine - 1 - CONTEXT_RADIUS);
  const endIdx = Math.min(lines.length, safeLine + CONTEXT_RADIUS);
  return {
    codeExcerpt: lines.slice(startIdx, endIdx).join("\n"),
    excerptStartLine: startIdx + 1,
  };
}

const NON_USER_PATH_RE =
  /(?:^<frozen\b|\/(?:site-packages|dist-packages)\/|\/lib\/python\d+(?:\.\d+)?\/|\/python\d+(?:\.\d+)?\/lib\/|\/\.?venv\/|\/exply\/backend\/app\/)/i;

function isNonUserFrame(filePath: string): boolean {
  const normalized = filePath.trim().replace(/\\/g, "/");
  if (!normalized) {
    return true;
  }
  return NON_USER_PATH_RE.test(normalized);
}

export function extractLineFromErrorText(errorText: string): number | null {
  const fileFrames = [...errorText.matchAll(/File\s+"([^"]*)",\s*line\s+(\d+)/g)];
  if (fileFrames.length > 0) {
    const userFrames = fileFrames.filter((m) => !isNonUserFrame(m[1]));
    const chosen = userFrames.length > 0 ? userFrames[userFrames.length - 1] : fileFrames[fileFrames.length - 1];
    return Number(chosen[2]);
  }
  const genericMatches = [...errorText.matchAll(/\bline\s+(\d+)\b/gi)];
  if (genericMatches.length > 0) {
    return Number(genericMatches[genericMatches.length - 1][1]);
  }
  return null;
}

export function sanitizeDiagnosticMessage(message: string): string {
  // Replace file:/// URIs (including URL-encoded spaces/drive letters) with basename only.
  return message.replace(/file:\/\/\/[^\s,)"']+/gi, (match) => {
    const decoded = (() => {
      try {
        return decodeURIComponent(match);
      } catch {
        return match;
      }
    })();
    const parts = decoded.replace(/\\/g, "/").split("/");
    return parts[parts.length - 1] || "file.py";
  });
}
