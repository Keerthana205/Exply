import { describe, expect, it, vi } from "vitest";
import type * as vscode from "vscode";
import { parseWebviewMessage } from "../shared/messages";
import {
  SupabaseAuthClient,
  parseAuthCallbackType,
} from "../src/auth/supabaseAuth";

function makeMemorySecrets() {
  const map = new Map<string, string>();
  const storage = {
    get: vi.fn(async (key: string) => map.get(key)),
    store: vi.fn(async (key: string, value: string) => {
      map.set(key, value);
    }),
    delete: vi.fn(async (key: string) => {
      map.delete(key);
    }),
    onDidChange: vi.fn(),
  } as unknown as vscode.SecretStorage;
  return { storage, map };
}

function fakeJwt(email: string): string {
  const header = Buffer.from(JSON.stringify({ alg: "HS256" })).toString("base64url");
  const payload = Buffer.from(JSON.stringify({ email })).toString("base64url");
  return `${header}.${payload}.sig`;
}

function makeUri(query = "", fragment = ""): vscode.Uri {
  return {
    scheme: "vscode",
    authority: "exply-local.exply",
    path: "/auth-callback",
    query,
    fragment,
  } as unknown as vscode.Uri;
}

describe("Password recovery flow", () => {
  it("distinguishes recovery, oauth, and error callbacks", () => {
    expect(parseAuthCallbackType(makeUri("type=recovery&code=abc"))).toBe("recovery");
    expect(
      parseAuthCallbackType(makeUri("", "access_token=a&refresh_token=b&type=recovery"))
    ).toBe("recovery");
    expect(
      parseAuthCallbackType(makeUri("", "access_token=a&refresh_token=b"))
    ).toBe("oauth");
    expect(
      parseAuthCallbackType(makeUri("error=access_denied&error_description=Link+expired"))
    ).toBe("error");
  });

  it("handles valid implicit recovery callback and persists separately", async () => {
    const { storage, map } = makeMemorySecrets();
    const client = new SupabaseAuthClient(storage, () => ({
      supabaseUrl: "https://example.supabase.co",
      publishableKey: "sb_publishable_test",
      backendUrl: "http://127.0.0.1:8000",
    }));

    const token = fakeJwt("user@example.com");
    const session = await client.completeRecoveryFromUri(
      makeUri("", `access_token=${token}&refresh_token=ref-1&type=recovery`)
    );

    expect(session.email).toBe("user@example.com");
    expect(await client.getRecoverySession()).not.toBeNull();
    // Does not sign in normal app session prematurely.
    expect(await client.getSession()).toBeNull();
    expect(map.has("exply.recoverySession")).toBe(true);
  });

  it("exchanges PKCE code and deletes single-use verifier", async () => {
    const { storage, map } = makeMemorySecrets();
    const token = fakeJwt("pkce@example.com");
    const fetchMock = vi
      .fn<typeof fetch>()
      // 1. resetPassword -> /v1/auth/recover
      .mockResolvedValueOnce(new Response(JSON.stringify({ msg: "ok" }), { status: 200 }))
      // 2. completeRecoveryFromUri -> /v1/auth/exchange
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({ access_token: token, refresh_token: "pkce-ref" }),
          { status: 200 }
        )
      );

    const client = new SupabaseAuthClient(
      storage,
      () => ({
        supabaseUrl: "https://example.supabase.co",
        publishableKey: "sb_publishable_test",
        backendUrl: "http://127.0.0.1:8000",
      }),
      fetchMock
    );

    await client.resetPassword(
      "pkce@example.com",
      "vscode://exply-local.exply/auth-callback"
    );
    expect(map.has("exply.recoveryPkceVerifier")).toBe(true);

    const session = await client.completeRecoveryFromUri(
      makeUri("type=recovery&code=auth-code-1")
    );
    expect(session.email).toBe("pkce@example.com");
    expect(map.has("exply.recoveryPkceVerifier")).toBe(false);
    expect(await client.getRecoverySession()).not.toBeNull();
  });

  it("handles PKCE recovery callback even when Supabase omits type=recovery", async () => {
    const { storage, map } = makeMemorySecrets();
    const token = fakeJwt("pkce-notype@example.com");
    const fetchMock = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(new Response(JSON.stringify({ msg: "ok" }), { status: 200 }))
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({ access_token: token, refresh_token: "pkce-ref-2" }),
          { status: 200 }
        )
      );

    const client = new SupabaseAuthClient(
      storage,
      () => ({
        supabaseUrl: "https://example.supabase.co",
        publishableKey: "sb_publishable_test",
        backendUrl: "http://127.0.0.1:8000",
      }),
      fetchMock
    );

    await client.resetPassword(
      "pkce-notype@example.com",
      "vscode://exply-local.exply/auth-callback"
    );
    expect(await client.hasPendingRecoveryPkce()).toBe(true);

    const session = await client.completeRecoveryFromUri(makeUri("code=auth-code-no-type"));
    expect(session.email).toBe("pkce-notype@example.com");
    expect(map.has("exply.recoveryPkceVerifier")).toBe(false);
    expect(await client.getRecoverySession()).not.toBeNull();
  });

  it("rejects invalid or expired recovery callbacks and cleans up", async () => {
    const { storage } = makeMemorySecrets();
    const client = new SupabaseAuthClient(storage, () => ({
      supabaseUrl: "https://example.supabase.co",
      publishableKey: "sb_publishable_test",
      backendUrl: "http://127.0.0.1:8000",
    }));

    await expect(
      client.completeRecoveryFromUri(
        makeUri("", "error=otp_expired&error_description=Email+link+is+invalid+or+has+expired")
      )
    ).rejects.toThrow(/invalid or has expired/i);
    expect(await client.getRecoverySession()).toBeNull();

    await expect(
      client.completeRecoveryFromUri(makeUri("", "access_token=a&refresh_token=b"))
    ).rejects.toThrow(/password reset link isn't valid/i);
  });

  it("updates password successfully and clears recovery and session state", async () => {
    const { storage } = makeMemorySecrets();
    const token = fakeJwt("reset@example.com");
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValueOnce(
      new Response(JSON.stringify({ ok: true }), { status: 200 })
    );

    const client = new SupabaseAuthClient(
      storage,
      () => ({
        supabaseUrl: "https://example.supabase.co",
        publishableKey: "sb_publishable_test",
        backendUrl: "http://127.0.0.1:8000",
      }),
      fetchMock
    );

    await client.completeRecoveryFromUri(
      makeUri("", `access_token=${token}&refresh_token=ref-2&type=recovery`)
    );

    await expect(client.updatePasswordWithRecovery("")).rejects.toThrow(/enter a new password/i);
    await expect(client.updatePasswordWithRecovery("123")).rejects.toThrow(/at least 6/i);

    await client.updatePasswordWithRecovery("NewValidPass1!");
    expect(await client.getRecoverySession()).toBeNull();
    expect(await client.getSession()).toBeNull();
  });

  it("handles failed password update and clears recovery state on 401", async () => {
    const { storage } = makeMemorySecrets();
    const token = fakeJwt("fail@example.com");
    const fetchMock = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ msg: "Server error" }), { status: 500 })
      )
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ msg: "JWT expired" }), { status: 401 })
      );

    const client = new SupabaseAuthClient(
      storage,
      () => ({
        supabaseUrl: "https://example.supabase.co",
        publishableKey: "sb_publishable_test",
        backendUrl: "http://127.0.0.1:8000",
      }),
      fetchMock
    );

    await client.completeRecoveryFromUri(
      makeUri("", `access_token=${token}&refresh_token=ref-3&type=recovery`)
    );

    await expect(client.updatePasswordWithRecovery("NewValidPass1!")).rejects.toThrow(
      /server error/i
    );
    expect(await client.getRecoverySession()).not.toBeNull();

    await expect(client.updatePasswordWithRecovery("NewValidPass1!")).rejects.toThrow(
      /expired/i
    );
    expect(await client.getRecoverySession()).toBeNull();
  });

  it("keeps normal Google OAuth callback working and blocks recovery callbacks", async () => {
    const { storage } = makeMemorySecrets();
    const client = new SupabaseAuthClient(storage, () => ({
      supabaseUrl: "https://example.supabase.co",
      publishableKey: "sb_publishable_test",
      backendUrl: "http://127.0.0.1:8000",
    }));

    const token = fakeJwt("google@example.com");
    await expect(
      client.completeOAuthFromUri(
        makeUri("", `access_token=${token}&refresh_token=r&type=recovery`)
      )
    ).rejects.toThrow(/for resetting your password, not signing in with Google/i);

    const session = await client.completeOAuthFromUri(
      makeUri("", `access_token=${token}&refresh_token=g-ref`)
    );
    expect(session.email).toBe("google@example.com");
    expect(await client.getSession()).not.toBeNull();
  });

  it("parses updatePassword and cancelRecovery messages", () => {
    expect(
      parseWebviewMessage({
        type: "updatePassword",
        requestId: "u1",
        payload: { password: "secret", confirmPassword: "secret" },
      })
    ).toEqual({
      type: "updatePassword",
      requestId: "u1",
      payload: { password: "secret", confirmPassword: "secret" },
    });

    expect(
      parseWebviewMessage({
        type: "cancelRecovery",
        requestId: "c1",
        payload: {},
      })
    ).toEqual({ type: "cancelRecovery", requestId: "c1", payload: {} });
  });

  it("blocks sign-in when email is not verified", async () => {
    const { storage } = makeMemorySecrets();
    const token = fakeJwt("unverified@example.com");
    const fetchMock = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            error_code: "email_not_confirmed",
            msg: "Email not confirmed",
          }),
          { status: 400 }
        )
      )
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            access_token: token,
            refresh_token: "r1",
            user: {
              email: "unverified@example.com",
              email_confirmed_at: null,
            },
          }),
          { status: 200 }
        )
      );

    const client = new SupabaseAuthClient(
      storage,
      () => ({
        supabaseUrl: "https://example.supabase.co",
        publishableKey: "sb_publishable_test",
        backendUrl: "http://127.0.0.1:8000",
      }),
      fetchMock
    );

    await expect(
      client.signIn("unverified@example.com", "password123")
    ).rejects.toThrow(/verify your email address before signing in/i);
    expect(await client.getSession()).toBeNull();

    await expect(
      client.signIn("unverified@example.com", "password123")
    ).rejects.toThrow(/verify your email address before signing in/i);
    expect(await client.getSession()).toBeNull();
  });
});
