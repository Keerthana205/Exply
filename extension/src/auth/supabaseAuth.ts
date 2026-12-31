import crypto from "node:crypto";
import type * as vscode from "vscode";

const SECRET_SESSION_KEY = "exply.supabaseSession";
const SECRET_RECOVERY_SESSION_KEY = "exply.recoverySession";
const SECRET_PKCE_VERIFIER_KEY = "exply.recoveryPkceVerifier";
const AUTH_TIMEOUT_MS = 15000;

export type AuthCallbackKind = "recovery" | "oauth" | "error";

function toBase64Url(buf: Buffer): string {
  return buf
    .toString("base64")
    .replace(/\+/g, "-")
    .replace(/\//g, "_")
    .replace(/=+$/g, "");
}

function generatePkcePair(): { verifier: string; challenge: string } {
  const verifier = toBase64Url(crypto.randomBytes(32));
  const challenge = toBase64Url(
    crypto.createHash("sha256").update(verifier, "ascii").digest()
  );
  return { verifier, challenge };
}

function friendlyAuthError(raw: string): string {
  const lower = raw.toLowerCase();
  if (
    lower.includes("expired") ||
    lower.includes("otp_expired") ||
    lower.includes("invalid grant") ||
    lower.includes("invalid or has expired")
  ) {
    return "This password reset link is invalid or has expired. Request a new reset link.";
  }
  if (lower.includes("already used") || lower.includes("reused")) {
    return "This password reset link has already been used. Request a new reset link.";
  }
  return raw;
}

export function parseAuthCallbackType(uri: Pick<vscode.Uri, "query" | "fragment">): AuthCallbackKind {
  const fragmentParams = new URLSearchParams(uri.fragment);
  const queryParams = new URLSearchParams(uri.query);

  if (
    fragmentParams.get("error") ||
    fragmentParams.get("error_description") ||
    queryParams.get("error") ||
    queryParams.get("error_description")
  ) {
    return "error";
  }

  const flowType = (
    fragmentParams.get("type") ||
    queryParams.get("type") ||
    ""
  ).toLowerCase();
  if (flowType === "recovery") {
    return "recovery";
  }
  return "oauth";
}

async function defaultAuthFetch(
  input: string | URL | Request,
  init: RequestInit = {}
): Promise<Response> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), AUTH_TIMEOUT_MS);
  try {
    return await globalThis.fetch(input, {
      ...init,
      signal: init.signal ?? controller.signal,
    });
  } finally {
    clearTimeout(timer);
  }
}

export interface StoredSession {
  accessToken: string;
  refreshToken: string;
  email: string;
}

export interface SupabaseAuthConfig {
  supabaseUrl: string;
  publishableKey: string;
  backendUrl?: string;
}

export class SupabaseAuthClient {
  constructor(
    private readonly secretStorage: vscode.SecretStorage,
    private readonly getConfig: () => SupabaseAuthConfig,
    private readonly fetchFn: typeof fetch = defaultAuthFetch
  ) {}

  isConfigured(): boolean {
    const cfg = this.getConfig();
    return cfg.supabaseUrl.trim().length > 0 && cfg.publishableKey.trim().length > 0;
  }

  async getSession(): Promise<StoredSession | null> {
    const raw = await this.secretStorage.get(SECRET_SESSION_KEY);
    if (!raw) {
      return null;
    }
    try {
      const parsed = JSON.parse(raw) as Partial<StoredSession>;
      if (
        typeof parsed.accessToken === "string" &&
        typeof parsed.refreshToken === "string" &&
        typeof parsed.email === "string"
      ) {
        return {
          accessToken: parsed.accessToken,
          refreshToken: parsed.refreshToken,
          email: parsed.email,
        };
      }
      return null;
    } catch {
      return null;
    }
  }

  async signUp(
    email: string,
    password: string,
    redirectTo?: string
  ): Promise<{ session: StoredSession | null; needsConfirmation: boolean }> {
    const cfg = this.requireConfig();
    const backendBase = cfg.backendUrl?.trim().replace(/\/$/, "");
    const baseUrl = cfg.supabaseUrl.trim().replace(/\/$/, "");
    const pubKey = cfg.publishableKey.trim();
    const fetchFn = this.fetchFn;
    let response: Response;
    try {
      const targetUrl = backendBase
        ? `${backendBase}/v1/auth/signup`
        : redirectTo
          ? `${baseUrl}/auth/v1/signup?redirect_to=${encodeURIComponent(redirectTo)}`
          : `${baseUrl}/auth/v1/signup`;
      const headers: Record<string, string> = backendBase
        ? { "Content-Type": "application/json" }
        : { apikey: pubKey, "Content-Type": "application/json" };
      const bodyPayload: Record<string, string> = { email, password };
      if (backendBase && redirectTo) {
        bodyPayload.redirect_to = redirectTo;
      }
      response = await fetchFn(targetUrl, {
        method: "POST",
        headers,
        body: JSON.stringify(bodyPayload),
      });
    } catch {
      throw new Error(
        "Unable to connect right now. Check your internet connection and try again."
      );
    }

    const data = (await response.json().catch(() => ({}))) as Record<string, unknown>;
    if (!response.ok) {
      throw new Error(this.extractErrorMessage(data, "Couldn't create your account right now. Please try again."));
    }

    if (
      typeof data.access_token !== "string" ||
      typeof data.refresh_token !== "string"
    ) {
      return { session: null, needsConfirmation: true };
    }

    const session = this.parseSessionResponse(data, email);
    await this.saveSession(session);
    return { session, needsConfirmation: false };
  }

  async signIn(email: string, password: string): Promise<StoredSession> {
    const cfg = this.requireConfig();
    const backendBase = cfg.backendUrl?.trim().replace(/\/$/, "");
    const baseUrl = cfg.supabaseUrl.trim().replace(/\/$/, "");
    const pubKey = cfg.publishableKey.trim();
    const fetchFn = this.fetchFn;
    let response: Response;
    try {
      const targetUrl = backendBase
        ? `${backendBase}/v1/auth/signin`
        : `${baseUrl}/auth/v1/token?grant_type=password`;
      const headers: Record<string, string> = backendBase
        ? { "Content-Type": "application/json" }
        : { apikey: pubKey, "Content-Type": "application/json" };
      response = await fetchFn(targetUrl, {
        method: "POST",
        headers,
        body: JSON.stringify({ email, password }),
      });
    } catch {
      throw new Error(
        "Unable to connect right now. Check your internet connection and try again."
      );
    }

    const data = (await response.json().catch(() => ({}))) as Record<string, unknown>;
    if (!response.ok) {
      const msg = this.extractErrorMessage(data, "Wrong email or password.");
      const errorCode =
        typeof data.error_code === "string" ? data.error_code.toLowerCase() : "";
      if (
        errorCode === "email_not_confirmed" ||
        msg.toLowerCase().includes("email not confirmed")
      ) {
        throw new Error("Please verify your email address before signing in.");
      }
      throw new Error(msg);
    }

    const user = data.user as Record<string, unknown> | undefined;
    if (
      user &&
      "email_confirmed_at" in user &&
      !user.email_confirmed_at &&
      !user.confirmed_at
    ) {
      throw new Error("Please verify your email address before signing in.");
    }

    const session = this.parseSessionResponse(data, email);
    await this.saveSession(session);
    return session;
  }

  async refreshSession(): Promise<StoredSession | null> {
    const existing = await this.getSession();
    if (!existing) {
      return null;
    }
    const cfg = this.getConfig();
    const backendBase = cfg.backendUrl?.trim().replace(/\/$/, "");
    if (!backendBase && (!cfg.supabaseUrl.trim() || !cfg.publishableKey.trim())) {
      return null;
    }

    const fetchFn = this.fetchFn;
    const targetUrl = backendBase
      ? `${backendBase}/v1/auth/refresh`
      : `${cfg.supabaseUrl.replace(/\/$/, "")}/auth/v1/token?grant_type=refresh_token`;
    const headers: Record<string, string> = backendBase
      ? { "Content-Type": "application/json" }
      : { apikey: cfg.publishableKey, "Content-Type": "application/json" };
    const response = await fetchFn(targetUrl, {
      method: "POST",
      headers,
      body: JSON.stringify({ refresh_token: existing.refreshToken }),
    });

    if (!response.ok) {
      await this.signOut();
      return null;
    }

    const data = (await response.json().catch(() => ({}))) as Record<string, unknown>;
    try {
      const refreshed = this.parseSessionResponse(data, existing.email);
      await this.saveSession(refreshed);
      return refreshed;
    } catch {
      await this.signOut();
      return null;
    }
  }

  async signOut(): Promise<void> {
    await this.secretStorage.delete(SECRET_SESSION_KEY);
  }

  async getRecoverySession(): Promise<StoredSession | null> {
    const raw = await this.secretStorage.get(SECRET_RECOVERY_SESSION_KEY);
    if (!raw) {
      return null;
    }
    try {
      const parsed = JSON.parse(raw) as Partial<StoredSession>;
      if (
        typeof parsed.accessToken === "string" &&
        typeof parsed.refreshToken === "string" &&
        typeof parsed.email === "string"
      ) {
        return {
          accessToken: parsed.accessToken,
          refreshToken: parsed.refreshToken,
          email: parsed.email,
        };
      }
      return null;
    } catch {
      return null;
    }
  }

  async hasPendingRecoveryPkce(): Promise<boolean> {
    const verifier = await this.secretStorage.get(SECRET_PKCE_VERIFIER_KEY);
    return typeof verifier === "string" && verifier.length > 0;
  }

  async clearRecoverySession(): Promise<void> {
    await this.secretStorage.delete(SECRET_RECOVERY_SESSION_KEY);
    await this.secretStorage.delete(SECRET_PKCE_VERIFIER_KEY);
  }

  async resetPassword(email: string, redirectTo?: string): Promise<void> {
    const cfg = this.requireConfig();
    const backendBase = cfg.backendUrl?.trim().replace(/\/$/, "");
    const baseUrl = cfg.supabaseUrl.trim().replace(/\/$/, "");
    const pubKey = cfg.publishableKey.trim();
    const pkce = generatePkcePair();
    await this.secretStorage.store(SECRET_PKCE_VERIFIER_KEY, pkce.verifier);

    let response: Response;
    try {
      const targetUrl = backendBase
        ? `${backendBase}/v1/auth/recover`
        : redirectTo
          ? `${baseUrl}/auth/v1/recover?redirect_to=${encodeURIComponent(redirectTo)}`
          : `${baseUrl}/auth/v1/recover`;
      const headers: Record<string, string> = backendBase
        ? { "Content-Type": "application/json" }
        : { apikey: pubKey, "Content-Type": "application/json" };
      const bodyPayload: Record<string, string> = {
        email,
        code_challenge: pkce.challenge,
        code_challenge_method: "s256",
      };
      if (backendBase && redirectTo) {
        bodyPayload.redirect_to = redirectTo;
      }
      response = await this.fetchFn(targetUrl, {
        method: "POST",
        headers,
        body: JSON.stringify(bodyPayload),
      });
    } catch {
      await this.secretStorage.delete(SECRET_PKCE_VERIFIER_KEY);
      throw new Error(
        "Unable to connect right now. Check your internet connection and try again."
      );
    }

    if (!response.ok) {
      await this.secretStorage.delete(SECRET_PKCE_VERIFIER_KEY);
      const data = (await response.json().catch(() => ({}))) as Record<string, unknown>;
      throw new Error(
        this.extractErrorMessage(data, "Could not send password reset email.")
      );
    }
  }

  async completeRecoveryFromUri(uri: vscode.Uri): Promise<StoredSession> {
    const cfg = this.requireConfig();
    const backendBase = cfg.backendUrl?.trim().replace(/\/$/, "");
    const baseUrl = cfg.supabaseUrl.trim().replace(/\/$/, "");
    const pubKey = cfg.publishableKey.trim();

    const fragmentParams = new URLSearchParams(uri.fragment);
    const queryParams = new URLSearchParams(uri.query);

    const errDesc =
      fragmentParams.get("error_description") ||
      queryParams.get("error_description") ||
      fragmentParams.get("error") ||
      queryParams.get("error");
    if (errDesc) {
      await this.clearRecoverySession();
      throw new Error(friendlyAuthError(errDesc));
    }

    const flowType = (
      fragmentParams.get("type") ||
      queryParams.get("type") ||
      ""
    ).toLowerCase();
    const authCode = queryParams.get("code") || fragmentParams.get("code");
    let accessToken =
      fragmentParams.get("access_token") || queryParams.get("access_token");
    let refreshToken =
      fragmentParams.get("refresh_token") || queryParams.get("refresh_token");
    const hasPendingPkce = await this.hasPendingRecoveryPkce();

    if (flowType !== "recovery" && !(authCode && hasPendingPkce && !accessToken)) {
      throw new Error("That password reset link isn't valid. Request a new link and try again.");
    }

    if (authCode && (!accessToken || !refreshToken)) {
      const verifier = await this.secretStorage.get(SECRET_PKCE_VERIFIER_KEY);
      await this.secretStorage.delete(SECRET_PKCE_VERIFIER_KEY);
      if (!verifier) {
        await this.clearRecoverySession();
        throw new Error(
          "This password reset link could not be verified in this window. Request a new reset link."
        );
      }

      const targetUrl = backendBase
        ? `${backendBase}/v1/auth/exchange`
        : `${baseUrl}/auth/v1/token?grant_type=pkce`;
      const headers: Record<string, string> = backendBase
        ? { "Content-Type": "application/json" }
        : { apikey: pubKey, "Content-Type": "application/json" };

      let response: Response;
      try {
        response = await this.fetchFn(targetUrl, {
          method: "POST",
          headers,
          body: JSON.stringify({
            auth_code: authCode,
            code_verifier: verifier,
          }),
        });
      } catch {
        await this.clearRecoverySession();
        throw new Error(
          "Unable to connect right now. Check your internet connection and try again."
        );
      }

      const data = (await response.json().catch(() => ({}))) as Record<string, unknown>;
      if (!response.ok) {
        await this.clearRecoverySession();
        const rawErr = this.extractErrorMessage(
          data,
          "This password reset link is invalid or has expired."
        );
        throw new Error(friendlyAuthError(rawErr));
      }
      accessToken =
        typeof data.access_token === "string" ? data.access_token : null;
      refreshToken =
        typeof data.refresh_token === "string" ? data.refresh_token : null;
    }

    if (!accessToken || !refreshToken) {
      await this.clearRecoverySession();
      throw new Error(
        "This password reset link is invalid or has expired. Request a new reset link."
      );
    }

    const email = this.extractEmailFromJwt(accessToken) ?? "";
    const session: StoredSession = { accessToken, refreshToken, email };
    await this.secretStorage.delete(SECRET_PKCE_VERIFIER_KEY);
    await this.secretStorage.store(
      SECRET_RECOVERY_SESSION_KEY,
      JSON.stringify(session)
    );
    return session;
  }

  async updatePasswordWithRecovery(newPassword: string): Promise<void> {
    if (!newPassword) {
      throw new Error("Please enter a new password.");
    }
    if (newPassword.length < 6) {
      throw new Error("Password must be at least 6 characters.");
    }

    const recoverySession = await this.getRecoverySession();
    if (!recoverySession) {
      throw new Error(
        "Your reset link expired. Request a new one to change your password."
      );
    }

    const cfg = this.requireConfig();
    const backendBase = cfg.backendUrl?.trim().replace(/\/$/, "");
    const baseUrl = cfg.supabaseUrl.trim().replace(/\/$/, "");
    const pubKey = cfg.publishableKey.trim();

    let response: Response;
    try {
      if (backendBase) {
        response = await this.fetchFn(`${backendBase}/v1/auth/update-password`, {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            Authorization: `Bearer ${recoverySession.accessToken}`,
          },
          body: JSON.stringify({ password: newPassword }),
        });
      } else {
        response = await this.fetchFn(`${baseUrl}/auth/v1/user`, {
          method: "PUT",
          headers: {
            apikey: pubKey,
            "Content-Type": "application/json",
            Authorization: `Bearer ${recoverySession.accessToken}`,
          },
          body: JSON.stringify({ password: newPassword }),
        });
      }
    } catch {
      throw new Error(
        "Unable to connect right now. Check your internet connection and try again."
      );
    }

    if (!response.ok) {
      const data = (await response.json().catch(() => ({}))) as Record<string, unknown>;
      const rawErr = this.extractErrorMessage(
        data,
        "Could not update password."
      );
      if (response.status === 401) {
        await this.clearRecoverySession();
        throw new Error(
          "Your password reset link has expired. Request a new reset link."
        );
      }
      throw new Error(friendlyAuthError(rawErr));
    }

    await this.clearRecoverySession();
    await this.signOut();
  }

  getGoogleOAuthUrl(redirectTo: string): string {
    const cfg = this.requireConfig();
    const baseUrl = cfg.supabaseUrl.trim().replace(/\/$/, "");
    const params = new URLSearchParams({
      provider: "google",
      redirect_to: redirectTo,
    });
    return `${baseUrl}/auth/v1/authorize?${params.toString()}`;
  }

  async completeOAuthFromUri(uri: vscode.Uri): Promise<StoredSession> {
    const cfg = this.requireConfig();
    const baseUrl = cfg.supabaseUrl.trim().replace(/\/$/, "");
    const pubKey = cfg.publishableKey.trim();

    // Parse tokens from URL fragment (#access_token=...&refresh_token=...)
    // or error params from query/fragment.
    const fragmentParams = new URLSearchParams(uri.fragment);
    const queryParams = new URLSearchParams(uri.query);

    const errDesc =
      fragmentParams.get("error_description") ||
      queryParams.get("error_description") ||
      fragmentParams.get("error") ||
      queryParams.get("error");
    if (errDesc) {
      throw new Error(errDesc);
    }

    const flowType = (
      fragmentParams.get("type") ||
      queryParams.get("type") ||
      ""
    ).toLowerCase();
    if (flowType === "recovery") {
      throw new Error(
        "This link is for resetting your password, not signing in with Google."
      );
    }

    const accessToken =
      fragmentParams.get("access_token") || queryParams.get("access_token");
    const refreshToken =
      fragmentParams.get("refresh_token") || queryParams.get("refresh_token");

    if (!accessToken || !refreshToken) {
      throw new Error(
        "Google sign-in could not be completed. Please try again."
      );
    }

    // Extract email directly from the returned JWT so sign-in completes
    // immediately without waiting on an extra network round-trip.
    let email = this.extractEmailFromJwt(accessToken) ?? "";
    if (!email) {
      const controller = new AbortController();
      const timeout = setTimeout(() => controller.abort(), 5000);
      try {
        const userResp = await this.fetchFn(`${baseUrl}/auth/v1/user`, {
          method: "GET",
          headers: {
            apikey: pubKey,
            Authorization: `Bearer ${accessToken}`,
          },
          signal: controller.signal,
        });
        if (userResp.ok) {
          const userData = (await userResp.json().catch(() => ({}))) as Record<
            string,
            unknown
          >;
          if (typeof userData.email === "string") {
            email = userData.email;
          }
        }
      } catch {
        // Fallback below if network fails or times out.
      } finally {
        clearTimeout(timeout);
      }
    }

    if (!email) {
      email = "Google user";
    }

    const session: StoredSession = { accessToken, refreshToken, email };
    await this.saveSession(session);
    return session;
  }

  private extractEmailFromJwt(token: string): string | null {
    try {
      const parts = token.split(".");
      if (parts.length !== 3) {
        return null;
      }
      const padded = parts[1].replace(/-/g, "+").replace(/_/g, "/");
      const json = Buffer.from(padded, "base64").toString("utf8");
      const payload = JSON.parse(json) as Record<string, unknown>;
      return typeof payload.email === "string" ? payload.email : null;
    } catch {
      return null;
    }
  }

  private async saveSession(session: StoredSession): Promise<void> {
    await this.secretStorage.store(SECRET_SESSION_KEY, JSON.stringify(session));
  }

  private requireConfig(): SupabaseAuthConfig {
    const cfg = this.getConfig();
    if (!cfg.supabaseUrl.trim() || !cfg.publishableKey.trim()) {
      throw new Error(
        "Exply isn't connected yet. Open Exply settings to finish setup."
      );
    }
    return cfg;
  }

  private parseSessionResponse(
    data: Record<string, unknown>,
    fallbackEmail: string
  ): StoredSession {
    const accessToken = data.access_token;
    const refreshToken = data.refresh_token;
    const user = data.user as Record<string, unknown> | undefined;
    const email = typeof user?.email === "string" ? user.email : fallbackEmail;

    if (typeof accessToken !== "string" || typeof refreshToken !== "string") {
      throw new Error(
        "Account created. Please check your email to verify your account before signing in."
      );
    }
    return { accessToken, refreshToken, email };
  }

  private extractErrorMessage(data: Record<string, unknown>, fallback: string): string {
    if (typeof data.error_description === "string" && data.error_description) {
      return data.error_description;
    }
    if (typeof data.msg === "string" && data.msg) {
      return data.msg;
    }
    if (typeof data.message === "string" && data.message) {
      return data.message;
    }
    return fallback;
  }
}
