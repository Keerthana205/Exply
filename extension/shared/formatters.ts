export function formatWaitDuration(seconds: number): string {
  if (!Number.isFinite(seconds) || seconds <= 0) {
    return "";
  }
  const rounded = Math.ceil(seconds);
  if (rounded < 60) {
    return `${rounded}s`;
  }
  const totalMinutes = Math.ceil(rounded / 60);
  const hours = Math.floor(totalMinutes / 60);
  const minutes = totalMinutes % 60;
  if (hours > 0 && minutes > 0) {
    return `${hours}h ${minutes}m`;
  }
  if (hours > 0) {
    return `${hours}h`;
  }
  return `${minutes}m`;
}

export function formatQuotaMessage(message: string, retryAfter?: number): string {
  const base = message.trim() || "AI usage limit reached.";
  if (retryAfter === undefined || !Number.isFinite(retryAfter) || retryAfter <= 0) {
    return base;
  }
  const wait = formatWaitDuration(retryAfter);
  if (!wait) {
    return base;
  }
  const cleaned = base
    .replace(/\s*(?:Wait a moment and try again|(?:Please\s+)?try again (?:later|shortly|in a minute))\.?$/i, "")
    .trim();
  const prefix = cleaned || "AI usage limit reached.";
  return `${prefix} Try again in ${wait}.`;
}
