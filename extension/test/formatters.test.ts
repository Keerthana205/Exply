import { describe, expect, it } from "vitest";
import { formatQuotaMessage, formatWaitDuration } from "../shared/formatters";

describe("shared quota formatters", () => {
  it("formats wait durations across seconds, minutes, and hours", () => {
    expect(formatWaitDuration(0)).toBe("");
    expect(formatWaitDuration(-5)).toBe("");
    expect(formatWaitDuration(12.2)).toBe("13s");
    expect(formatWaitDuration(60)).toBe("1m");
    expect(formatWaitDuration(125)).toBe("3m");
    expect(formatWaitDuration(3600)).toBe("1h");
    expect(formatWaitDuration(3661)).toBe("1h 2m");
    expect(formatWaitDuration(86400)).toBe("24h");
  });

  it("formats quota messages with and without retryAfter", () => {
    expect(
      formatQuotaMessage("Daily AI limit reached for your account.", 3660)
    ).toBe("Daily AI limit reached for your account. Try again in 1h 1m.");

    expect(
      formatQuotaMessage("Daily AI limit reached for your account.", undefined)
    ).toBe("Daily AI limit reached for your account.");

    expect(formatQuotaMessage("Rate limited.", 0)).toBe("Rate limited.");
    expect(formatQuotaMessage("", 45)).toBe(
      "AI usage limit reached. Try again in 45s."
    );
    expect(
      formatQuotaMessage("AI limit reached. Try again later.", 60)
    ).toBe("AI limit reached. Try again in 1m.");
    expect(
      formatQuotaMessage(
        "You're sending requests too quickly. Wait a moment and try again.",
        45
      )
    ).toBe("You're sending requests too quickly. Try again in 45s.");
    expect(
      formatQuotaMessage(
        "The AI is busy right now. Please try again in a minute.",
        60
      )
    ).toBe("The AI is busy right now. Try again in 1m.");
  });
});
