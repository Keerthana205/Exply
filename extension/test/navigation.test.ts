import { beforeEach, describe, expect, it, vi } from "vitest";

const { executeCommandMock, activeEditorRef } = vi.hoisted(() => ({
  executeCommandMock: vi.fn(async () => undefined),
  activeEditorRef: { current: undefined as unknown },
}));

vi.mock("vscode", () => ({
  commands: {
    executeCommand: executeCommandMock,
  },
  window: {
    get activeTextEditor() {
      return activeEditorRef.current;
    },
    visibleTextEditors: [],
    showInformationMessage: vi.fn(),
    showErrorMessage: vi.fn(),
    showWarningMessage: vi.fn(),
    createTextEditorDecorationType: vi.fn(() => ({ dispose: vi.fn() })),
    createOutputChannel: vi.fn(() => ({
      appendLine: vi.fn(),
      dispose: vi.fn(),
    })),
  },
  workspace: {
    getConfiguration: vi.fn(() => ({
      get: vi.fn((_key: string, fallback: unknown) => fallback),
    })),
    onDidChangeConfiguration: vi.fn(() => ({ dispose: vi.fn() })),
  },
  languages: {
    getDiagnostics: vi.fn(() => []),
  },
  ThemeColor: class {
    constructor(public id: string) {}
  },
  Uri: {
    joinPath: vi.fn((...parts: unknown[]) => ({ fsPath: parts.join("/"), toString: () => parts.join("/") })),
  },
  EventEmitter: class {
    event = () => ({ dispose: () => undefined });
    fire() {}
    dispose() {}
  },
}));

vi.mock("../src/context/diagnosticsCollector", () => ({
  collectActiveDiagnostics: vi.fn(() => []),
}));

vi.mock("../src/editor/annotations", () => ({
  ExplanationAnnotations: class {
    clear() {}
    dispose() {}
    setVisible() {}
    apply() {}
  },
}));

import { ExplyViewProvider } from "../src/panel/ExplyViewProvider";

type ProviderHarness = {
  activeTab: string;
  profilePage: {
    open: boolean;
    loading: boolean;
    errorMessage: string | null;
    selfLevel: string;
    rpmUsed: number;
    rpmLimit: number;
    dailyUsed: number;
    dailyLimit: number;
    resetsInSeconds: number;
    dailyResetsInSeconds: number;
  };
  historyMenuOpen: boolean;
  learn: {
    sessionId: string | null;
    loading: boolean;
    errorMessage: string | null;
    messages: Array<{ role: string; kind: string; explanation?: unknown }>;
  };
  auth: { getSession: () => Promise<unknown> };
  backend: { requestJson: ReturnType<typeof vi.fn> };
  pushState: ReturnType<typeof vi.fn>;
  openTab: (tab: "learn" | "practice" | "progress") => Promise<void>;
  explainActiveSelection: () => Promise<void>;
};

function makeEditor() {
  return {
    document: {
      languageId: "python",
      fileName: "/workspace/sample.py",
      uri: { toString: () => "file:///workspace/sample.py" },
      getText: () => "x = 1\nprint(x)",
    },
    selection: {
      isEmpty: false,
      start: { line: 0, character: 0 },
      end: { line: 1, character: 8 },
    },
  };
}

function makeProvider(): ProviderHarness {
  const ctx = {
    extensionUri: { fsPath: "/ext", toString: () => "file:///ext" },
    secrets: {
      get: vi.fn(async () => undefined),
      store: vi.fn(async () => undefined),
      delete: vi.fn(async () => undefined),
    },
    globalState: {
      get: vi.fn(() => undefined),
      update: vi.fn(async () => undefined),
    },
    subscriptions: [],
  };
  const provider = new ExplyViewProvider(ctx as never) as unknown as ProviderHarness;
  provider.auth = {
    getSession: vi.fn(async () => ({
      accessToken: "token",
      refreshToken: "refresh",
      expiresAt: Date.now() + 60_000,
      email: "learner@example.com",
      userId: "user-1",
    })),
  };
  provider.backend = {
    requestJson: vi.fn(async () => ({
      session_id: "sess-1",
      fallback: false,
      explanation: {
        summary: "Assigns 1 to x and prints it.",
        notes: [],
        steps: [
          {
            line_number: 1,
            title: "Assign x",
            explanation: "Sets x to 1.",
          },
        ],
        pitfalls: [],
        key_takeaway: "print outputs the value.",
      },
    })),
  };
  provider.pushState = vi.fn(async () => undefined);
  return provider;
}

describe("ExplyViewProvider sidebar navigation", () => {
  beforeEach(() => {
    executeCommandMock.mockClear();
    activeEditorRef.current = makeEditor();
  });

  it("closes Profile and history popover when openTab navigates to another tab", async () => {
    const provider = makeProvider();
    provider.activeTab = "progress";
    provider.historyMenuOpen = true;
    provider.profilePage = {
      open: true,
      loading: false,
      errorMessage: null,
      selfLevel: "intermediate",
      rpmUsed: 2,
      rpmLimit: 10,
      dailyUsed: 5,
      dailyLimit: 30,
      resetsInSeconds: 30,
      dailyResetsInSeconds: 3600,
    };

    await provider.openTab("learn");

    expect(provider.activeTab).toBe("learn");
    expect(provider.profilePage.open).toBe(false);
    expect(provider.profilePage.selfLevel).toBe("intermediate");
    expect(provider.profilePage.dailyUsed).toBe(5);
    expect(provider.historyMenuOpen).toBe(false);
    expect(executeCommandMock).toHaveBeenCalledWith("exply.sidebar.focus");
    expect(provider.pushState).toHaveBeenCalledTimes(1);

    await provider.openTab("practice");
    expect(provider.activeTab).toBe("practice");
    expect(provider.profilePage.open).toBe(false);

    await provider.openTab("progress");
    expect(provider.activeTab).toBe("progress");
    expect(provider.profilePage.open).toBe(false);
  });

  it("navigates from Profile to Learn and renders the explanation once when running explainActiveSelection", async () => {
    const provider = makeProvider();
    provider.activeTab = "practice";
    provider.historyMenuOpen = true;
    provider.profilePage = {
      ...provider.profilePage,
      open: true,
      selfLevel: "beginner",
    };

    await provider.explainActiveSelection();

    expect(provider.activeTab).toBe("learn");
    expect(provider.profilePage.open).toBe(false);
    expect(provider.historyMenuOpen).toBe(false);
    expect(provider.learn.sessionId).toBe("sess-1");
    expect(provider.learn.loading).toBe(false);
    expect(provider.learn.errorMessage).toBeNull();
    expect(provider.learn.messages).toHaveLength(2);
    expect(provider.learn.messages[0].role).toBe("user");
    expect(provider.learn.messages[1].role).toBe("assistant");
    expect(provider.learn.messages[1].kind).toBe("explanation");
    expect(provider.backend.requestJson).toHaveBeenCalledTimes(1);
    expect(provider.backend.requestJson).toHaveBeenCalledWith(
      "/v1/explain",
      expect.objectContaining({ method: "POST" })
    );
  });

  it("navigates from Progress to Learn when running explainActiveSelection", async () => {
    const provider = makeProvider();
    provider.activeTab = "progress";
    provider.profilePage = { ...provider.profilePage, open: false };

    await provider.explainActiveSelection();

    expect(provider.activeTab).toBe("learn");
    expect(provider.profilePage.open).toBe(false);
    expect(provider.learn.messages).toHaveLength(2);
    expect(provider.backend.requestJson).toHaveBeenCalledTimes(1);
  });
});
