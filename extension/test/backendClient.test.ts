import { describe, expect, it, vi } from "vitest";
import { BackendApiError, BackendClient } from "../src/api/backendClient";

describe("BackendClient", () => {
  it("reports ready when /health returns 200 ok", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(
        JSON.stringify({ status: "ok", ai_configured: true, db_reachable: true }),
        { status: 200, headers: { "Content-Type": "application/json" } }
      )
    );
    const client = new BackendClient(
      () => "http://127.0.0.1:8000",
      {
        getAccessToken: async () => "token-1",
        refreshAccessToken: async () => "token-2",
      },
      fetchMock as unknown as typeof fetch
    );

    const status = await client.checkHealth();
    expect(status.state).toBe("ready");
    expect(status.aiConfigured).toBe(true);
    expect(status.dbReachable).toBe(true);
  });

  it("refreshes token once and retries after 401 (T-03)", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            error: { code: "UNAUTHENTICATED", message: "Expired", request_id: "r1" },
          }),
          { status: 401, headers: { "Content-Type": "application/json" } }
        )
      )
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ self_level: "beginner" }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        })
      );

    const refreshAccessToken = vi.fn().mockResolvedValue("fresh-token");
    const client = new BackendClient(
      () => "http://127.0.0.1:8000",
      {
        getAccessToken: async () => "expired-token",
        refreshAccessToken,
      },
      fetchMock as unknown as typeof fetch
    );

    const result = await client.requestJson<{ self_level: string }>("/v1/profile");
    expect(result.self_level).toBe("beginner");
    expect(refreshAccessToken).toHaveBeenCalledTimes(1);
    expect(fetchMock).toHaveBeenCalledTimes(2);
    const secondHeaders = fetchMock.mock.calls[1][1].headers as Headers;
    expect(secondHeaders.get("Authorization")).toBe("Bearer fresh-token");
  });

  it("reports disconnected when /health fails", async () => {
    const fetchMock = vi.fn().mockRejectedValue(new Error("ECONNREFUSED"));
    const client = new BackendClient(
      () => "http://127.0.0.1:8000",
      {
        getAccessToken: async () => null,
        refreshAccessToken: async () => null,
      },
      fetchMock as unknown as typeof fetch
    );

    const status = await client.checkHealth();
    expect(status.state).toBe("disconnected");
    expect(status.message).toBe("Can't connect to Exply");
  });

  it("times out a hanging /health request", async () => {
    const fetchMock = vi.fn().mockImplementation(
      (_url: string, init?: RequestInit) =>
        new Promise((_resolve, reject) => {
          init?.signal?.addEventListener("abort", () =>
            reject(new Error("aborted"))
          );
        })
    );
    const client = new BackendClient(
      () => "http://127.0.0.1:8000",
      {
        getAccessToken: async () => null,
        refreshAccessToken: async () => null,
      },
      fetchMock as unknown as typeof fetch
    );

    const status = await client.checkHealth(30);
    expect(status.state).toBe("disconnected");
    expect(status.message).toBe("Can't connect to Exply");
  });

  it("preserves retryAfter from JSON body and Retry-After header on 429", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            error: {
              code: "AI_QUOTA",
              message: "Daily AI limit reached.",
              retry_after: 120.2,
            },
          }),
          { status: 429, headers: { "Content-Type": "application/json" } }
        )
      )
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            error: {
              code: "AI_QUOTA",
              message: "Rate limited.",
            },
          }),
          {
            status: 429,
            headers: {
              "Content-Type": "application/json",
              "Retry-After": "45",
            },
          }
        )
      );

    const client = new BackendClient(
      () => "http://127.0.0.1:8000",
      {
        getAccessToken: async () => "valid-token",
        refreshAccessToken: async () => null,
      },
      fetchMock as unknown as typeof fetch
    );

    await expect(client.requestJson("/v1/explain")).rejects.toMatchObject({
      status: 429,
      code: "AI_QUOTA",
      retryAfter: 121,
    });

    await expect(client.requestJson("/v1/explain")).rejects.toMatchObject({
      status: 429,
      code: "AI_QUOTA",
      retryAfter: 45,
    });
    expect(BackendApiError).toBeDefined();
  });
});
