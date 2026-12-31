import type { HealthStatus } from "../../shared/messages";
import { nodeHttpFetch } from "./nodeHttpFetch";

export interface TokenProvider {
  getAccessToken(): Promise<string | null>;
  refreshAccessToken(): Promise<string | null>;
}

export class BackendApiError extends Error {
  constructor(
    public readonly status: number,
    public readonly code: string,
    message: string,
    public readonly retryAfter?: number
  ) {
    super(message);
  }
}

export class BackendClient {
  constructor(
    private readonly getBaseUrl: () => string,
    private readonly tokenProvider: TokenProvider,
    private readonly fetchFn: typeof fetch = nodeHttpFetch
  ) {}

  async checkHealth(timeoutMs = 5000): Promise<HealthStatus> {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), timeoutMs);
    try {
      const fetchFn = this.fetchFn;
      const response = await fetchFn(
        `${this.getBaseUrl().replace(/\/$/, "")}/health`,
        { method: "GET", signal: controller.signal }
      );
      const data = (await response.json().catch(() => ({}))) as {
        status?: string;
        ai_configured?: boolean;
        db_reachable?: boolean;
      };
      const aiConfigured = Boolean(data.ai_configured);
      const dbReachable = Boolean(data.db_reachable);
      if (response.ok && data.status === "ok") {
        return {
          state: "ready",
          aiConfigured,
          dbReachable,
          message: "Connected",
        };
      }
      const missing: string[] = [];
      if (!aiConfigured) {
        missing.push("Gemini key");
      }
      if (!dbReachable) {
        missing.push("Supabase database");
      }
      return {
        state: "degraded",
        aiConfigured,
        dbReachable,
        message:
          missing.length > 0
            ? `Exply is starting, but still needs setup: ${missing.join(", ")}.`
            : "Backend degraded",
      };
    } catch (err) {
      console.warn(
        "Exply: /health check failed:",
        err instanceof Error ? `${err.name}: ${err.message}` : "Error"
      );
      return {
        state: "disconnected",
        aiConfigured: false,
        dbReachable: false,
        message: "Can't connect to Exply",
      };
    } finally {
      clearTimeout(timer);
    }
  }

  async requestJson<T>(path: string, init: RequestInit = {}): Promise<T> {
    const token = await this.tokenProvider.getAccessToken();
    if (!token) {
      throw new BackendApiError(401, "UNAUTHENTICATED", "Sign in required.");
    }

    const first = await this.doFetch(path, init, token);
    if (first.status !== 401) {
      return this.parseResponse<T>(first);
    }

    // T-03: On 401, refresh the session once and retry the request.
    const refreshed = await this.tokenProvider.refreshAccessToken();
    if (!refreshed) {
      throw new BackendApiError(
        401,
        "UNAUTHENTICATED",
        "Session expired. Please sign in again."
      );
    }

    const second = await this.doFetch(path, init, refreshed);
    return this.parseResponse<T>(second);
  }

  private async doFetch(
    path: string,
    init: RequestInit,
    token: string
  ): Promise<Response> {
    const url = `${this.getBaseUrl().replace(/\/$/, "")}${path}`;
    const headers = new Headers(init.headers);
    headers.set("Authorization", `Bearer ${token}`);
    if (init.body && !headers.has("Content-Type")) {
      headers.set("Content-Type", "application/json");
    }
    const fetchFn = this.fetchFn;
    return fetchFn(url, { ...init, headers });
  }

  private async parseResponse<T>(response: Response): Promise<T> {
    if (response.status === 204) {
      return undefined as T;
    }
    const data = (await response.json().catch(() => ({}))) as Record<string, unknown>;
    if (!response.ok) {
      const errObj = data.error as Record<string, unknown> | undefined;
      const code =
        typeof errObj?.code === "string" ? errObj.code : "BAD_REQUEST";
      const message =
        typeof errObj?.message === "string"
          ? errObj.message
          : "Something went wrong. Please try again.";
      const headerRetry = response.headers.get("Retry-After");
      const rawRetry =
        typeof errObj?.retry_after === "number"
          ? errObj.retry_after
          : headerRetry !== null
            ? Number(headerRetry)
            : undefined;
      const retryAfter =
        rawRetry !== undefined && Number.isFinite(rawRetry) && rawRetry > 0
          ? Math.ceil(rawRetry)
          : undefined;
      throw new BackendApiError(response.status, code, message, retryAfter);
    }
    return data as T;
  }
}
