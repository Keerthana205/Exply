import { describe, expect, it } from "vitest";
import { parseWebviewMessage } from "../shared/messages";

describe("parseWebviewMessage", () => {
  it("accepts valid ready, setTab, and openDoc messages", () => {
    expect(
      parseWebviewMessage({ type: "ready", requestId: "r1", payload: {} })
    ).toEqual({ type: "ready", requestId: "r1", payload: {} });

    expect(
      parseWebviewMessage({
        type: "setTab",
        requestId: "r2",
        payload: { tab: "practice" },
      })
    ).toEqual({
      type: "setTab",
      requestId: "r2",
      payload: { tab: "practice" },
    });

    expect(
      parseWebviewMessage({
        type: "openDoc",
        requestId: "r3",
        payload: { doc: "privacy" },
      })
    ).toEqual({
      type: "openDoc",
      requestId: "r3",
      payload: { doc: "privacy" },
    });

    expect(
      parseWebviewMessage({
        type: "openDoc",
        requestId: "r4",
        payload: { doc: "other" },
      })
    ).toBeNull();

    expect(
      parseWebviewMessage({
        type: "sendMentorMessage",
        requestId: "r5",
        payload: { message: "Why?", justExplain: false },
      })
    ).toEqual({
      type: "sendMentorMessage",
      requestId: "r5",
      payload: { message: "Why?", justExplain: false },
    });

    expect(
      parseWebviewMessage({
        type: "setWalkthroughStep",
        requestId: "r6",
        payload: { stepIndex: 2 },
      })
    ).toEqual({
      type: "setWalkthroughStep",
      requestId: "r6",
      payload: { stepIndex: 2 },
    });

    expect(
      parseWebviewMessage({
        type: "setWalkthroughStep",
        requestId: "r7",
        payload: { stepIndex: -1 },
      })
    ).toBeNull();
  });

  it("rejects unknown or malformed messages (T-02)", () => {
    expect(parseWebviewMessage(null)).toBeNull();
    expect(parseWebviewMessage("not an object")).toBeNull();
    expect(
      parseWebviewMessage({ type: "deleteEverything", requestId: "x", payload: {} })
    ).toBeNull();
    expect(
      parseWebviewMessage({ type: "setTab", requestId: "x", payload: { tab: "admin" } })
    ).toBeNull();
    expect(
      parseWebviewMessage({ type: "signUp", requestId: "x", payload: { email: "a@b.com", password: "123" } })
    ).toBeNull();
  });
});
