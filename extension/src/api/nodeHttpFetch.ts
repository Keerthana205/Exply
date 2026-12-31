import dns from "node:dns";
import http from "node:http";
import https from "node:https";
import net from "node:net";

export type HttpLogger = (message: string) => void;

let globalLogger: HttpLogger = (message) => console.log(message);

export function setNodeHttpLogger(logger: HttpLogger): void {
  globalLogger = logger;
}

function sanitizeUrl(parsedUrl: URL): string {
  const safe = new URL(parsedUrl.toString());
  safe.username = "";
  safe.password = "";
  for (const key of ["apikey", "token", "access_token", "refresh_token", "key"]) {
    if (safe.searchParams.has(key)) {
      safe.searchParams.set(key, "REDACTED");
    }
  }
  return safe.toString();
}

function createFastLookup(
  startTime: number,
  method: string,
  log: HttpLogger
): typeof dns.lookup {
  return ((
    hostname: string,
    options: dns.LookupOptions | number,
    callback: (
      err: NodeJS.ErrnoException | null,
      address: string | dns.LookupAddress[],
      family?: number
    ) => void
  ) => {
    const opts: dns.LookupOptions =
      typeof options === "number" ? { family: options } : options ?? {};
    const returnAll = Boolean(opts.all);
    const finish = (err: NodeJS.ErrnoException | null, addr?: string) => {
      if (err || !addr) {
        callback(err ?? new Error("DNS resolution failed."), returnAll ? [] : "", 4);
        return;
      }
      if (returnAll) {
        callback(null, [{ address: addr, family: 4 }]);
      } else {
        callback(null, addr, 4);
      }
    };

    if (net.isIP(hostname) !== 0 || hostname === "localhost") {
      dns.lookup(hostname, opts, callback as never);
      return;
    }

    log(`[http] dns_start elapsedMs=${Date.now() - startTime} method=${method} host=${hostname}`);
    let settled = false;
    const timer = setTimeout(() => {
      if (settled) {
        return;
      }
      settled = true;
      log(`[http] dns_resolve4_timeout elapsedMs=${Date.now() - startTime} method=${method} host=${hostname}`);
      dns.lookup(hostname, { ...opts, family: 4 }, callback as never);
    }, 5000);

    dns.resolve4(hostname, (err, addresses) => {
      if (settled) {
        return;
      }
      settled = true;
      clearTimeout(timer);
      if (!err && addresses.length > 0) {
        log(
          `[http] dns_resolve4_ok elapsedMs=${Date.now() - startTime} method=${method} addr=${addresses[0]}`
        );
        finish(null, addresses[0]);
        return;
      }
      log(
        `[http] dns_resolve4_fallback elapsedMs=${Date.now() - startTime} method=${method} err=${err?.code ?? "empty"}`
      );
      dns.lookup(hostname, { ...opts, family: 4 }, callback as never);
    });
  }) as typeof dns.lookup;
}

const SHARED_HTTP_AGENT = new http.Agent({ keepAlive: true, maxSockets: 10 });
const SHARED_HTTPS_AGENT = new https.Agent({ keepAlive: true, maxSockets: 10 });

/**
 * Lightweight HTTP/HTTPS client using Node core modules.
 * Avoids Electron/undici global fetch hangs inside VS Code's Extension Host.
 */
export function nodeHttpFetch(
  input: string | URL | Request,
  init: RequestInit = {}
): Promise<Response> {
  const urlStr =
    typeof input === "string"
      ? input
      : input instanceof URL
        ? input.toString()
        : input.url;
  const parsedUrl = new URL(urlStr);
  const client = parsedUrl.protocol === "https:" ? https : http;
  const method = init.method ?? "GET";
  const startTime = Date.now();
  const startIso = new Date(startTime).toISOString();
  const safeUrl = sanitizeUrl(parsedUrl);

  const headers: Record<string, string> = {};
  if (init.headers) {
    new Headers(init.headers).forEach((value, key) => {
      headers[key] = value;
    });
  }
  const hasApikey = Boolean(headers["apikey"]);

  const body =
    typeof init.body === "string"
      ? Buffer.from(init.body, "utf8")
      : init.body instanceof Buffer
        ? init.body
        : undefined;

  if (body && !headers["content-length"]) {
    headers["content-length"] = String(body.byteLength);
  }

  globalLogger(
    `[http] start time=${startIso} method=${method} url=${safeUrl} hasApikey=${hasApikey}`
  );

  return new Promise<Response>((resolve, reject) => {
    let settled = false;
    const finishResolve = (res: Response) => {
      if (settled) {
        return;
      }
      settled = true;
      clearTimeout(hardTimer);
      globalLogger(
        `[http] done elapsedMs=${Date.now() - startTime} method=${method} url=${safeUrl} status=${res.status}`
      );
      resolve(res);
    };
    const finishReject = (err: unknown) => {
      if (settled) {
        return;
      }
      settled = true;
      clearTimeout(hardTimer);
      const errName = err instanceof Error ? err.name : "Error";
      const errMsg = err instanceof Error ? err.message : String(err);
      globalLogger(
        `[http] error elapsedMs=${Date.now() - startTime} method=${method} url=${safeUrl} name=${errName} message=${errMsg}`
      );
      reject(err);
    };

    const customLookup = createFastLookup(startTime, method, globalLogger);
    const directAgent =
      parsedUrl.protocol === "https:" ? SHARED_HTTPS_AGENT : SHARED_HTTP_AGENT;

    const req = client.request(
      parsedUrl,
      {
        method,
        headers,
        family: 4,
        agent: directAgent,
        lookup: customLookup,
      },
      (res) => {
        globalLogger(
          `[http] headers elapsedMs=${Date.now() - startTime} method=${method} url=${safeUrl} status=${res.statusCode ?? 0}`
        );
        const chunks: Buffer[] = [];
        res.on("data", (chunk: Buffer) => chunks.push(chunk));
        res.on("end", () => {
          const responseBody = Buffer.concat(chunks).toString("utf8");
          const responseHeaders = new Headers();
          for (const [key, val] of Object.entries(res.headers)) {
            if (Array.isArray(val)) {
              for (const item of val) {
                responseHeaders.append(key, item);
              }
            } else if (typeof val === "string") {
              responseHeaders.set(key, val);
            }
          }
          finishResolve(
            new Response(
              res.statusCode === 204 ? null : responseBody,
              {
                status: res.statusCode ?? 500,
                statusText: res.statusMessage ?? "",
                headers: responseHeaders,
              }
            )
          );
        });
        res.on("error", finishReject);
      }
    );

    req.on("socket", (socket) => {
      socket.on("lookup", (err, _addr, family) => {
        globalLogger(
          `[http] lookup elapsedMs=${Date.now() - startTime} method=${method} family=${family} err=${err ? err.message : "none"}`
        );
      });
      socket.on("connect", () => {
        globalLogger(
          `[http] tcp_connect elapsedMs=${Date.now() - startTime} method=${method}`
        );
      });
      socket.on("secureConnect", () => {
        globalLogger(
          `[http] tls_connected elapsedMs=${Date.now() - startTime} method=${method}`
        );
      });
    });

    const hardTimer = setTimeout(() => {
      req.destroy();
      finishReject(new Error("Request timed out after 35s."));
    }, 35000);

    if (init.signal) {
      if (init.signal.aborted) {
        req.destroy();
        finishReject(new Error("aborted"));
        return;
      }
      const onAbort = () => {
        req.destroy();
        finishReject(new Error("aborted"));
      };
      init.signal.addEventListener("abort", onAbort, { once: true });
      req.on("close", () => {
        init.signal?.removeEventListener("abort", onAbort);
      });
    }

    req.on("error", finishReject);

    if (body) {
      req.write(body);
    }
    req.end();
    globalLogger(
      `[http] req_sent elapsedMs=${Date.now() - startTime} method=${method}`
    );
  });
}
