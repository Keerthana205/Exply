import { describe, expect, it } from "vitest";
import {
  shouldShowPracticeErrorBanner,
  shouldShowSwitchToGeneratedButton,
} from "../webview/PracticeView";

describe("Practice error banner visibility (BUG-07)", () => {
  it("shows banner for AI quota, unavailable, invalid output, and network errors", () => {
    expect(
      shouldShowPracticeErrorBanner(
        "Daily AI limit reached for your account. Try again in 24h."
      )
    ).toBe(true);
    expect(
      shouldShowPracticeErrorBanner("AI service is unavailable.")
    ).toBe(true);
    expect(
      shouldShowPracticeErrorBanner(
        "AI generation wasn't available and no Exercise library items are available."
      )
    ).toBe(true);
    expect(
      shouldShowPracticeErrorBanner("Could not load exercise.")
    ).toBe(true);
  });

  it("hides banner when error is null or cleared after successful retry", () => {
    expect(shouldShowPracticeErrorBanner(null)).toBe(false);
    expect(shouldShowPracticeErrorBanner("")).toBe(false);
    expect(shouldShowPracticeErrorBanner("   ")).toBe(false);
  });

  it("shows Switch to AI-generated only for Exercise library empty errors", () => {
    expect(
      shouldShowSwitchToGeneratedButton(
        "seed",
        "No Exercise library items are available for loops. Switch to AI-generated for a fresh exercise."
      )
    ).toBe(true);
    expect(
      shouldShowSwitchToGeneratedButton(
        "generated",
        "AI generation wasn't available and no Exercise library items are available."
      )
    ).toBe(false);
    expect(
      shouldShowSwitchToGeneratedButton("seed", "AI service is unavailable.")
    ).toBe(false);
  });
});
