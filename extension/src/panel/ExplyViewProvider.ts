import crypto from "node:crypto";
import * as vscode from "vscode";
import { formatQuotaMessage } from "../../shared/formatters";
import {
  type AppSnapshot,
  type DebugDiagnosis,
  type DiagnosticItem,
  type ExerciseItem,
  type ExplainData,
  type ExtensionToWebviewMessage,
  type HealthStatus,
  type LearnState,
  type PracticeState,
  type ProfilePageState,
  type ProgressAttemptItem,
  type ProgressConcept,
  type ProgressMisconception,
  type ProgressRecommendation,
  type ProgressSessionItem,
  type ProgressState,
  type ProgressSummary,
  type TabId,
  parseWebviewMessage,
} from "../../shared/messages";
import { BackendApiError, BackendClient } from "../api/backendClient";
import { nodeHttpFetch, setNodeHttpLogger } from "../api/nodeHttpFetch";
import { SupabaseAuthClient, parseAuthCallbackType } from "../auth/supabaseAuth";
import {
  extractLineExcerpt,
  extractLineFromErrorText,
  sanitizeDiagnosticMessage,
} from "../context/diagnosticsCollector";
import { InlineAnnotationManager } from "../context/inlineAnnotations";
import { validateSelection } from "../context/selectionCollector";

const EMPTY_LEARN: LearnState = {
  sessionId: null,
  codeContext: null,
  messages: [],
  activeStepIndex: 0,
  annotationsVisible: true,
  hints: [],
  debugMode: false,
  diagnostics: [],
  loading: false,
  quotaMessage: null,
  errorMessage: null,
};

const EMPTY_PRACTICE: PracticeState = {
  screen: "list",
  selectedConcept: "",
  selectedType: "",
  source: "generated",
  reason: null,
  fallback: false,
  currentExercise: null,
  attemptKey: null,
  feedback: null,
  hints: [],
  excludeIds: [],
  loading: false,
  errorMessage: null,
};

const EMPTY_PROGRESS: ProgressState = {
  loaded: false,
  loading: false,
  errorMessage: null,
  section: "overview",
  summary: null,
  concepts: [],
  misconceptions: [],
  recommendations: [],
  history: [],
  sessions: [],
  deleteSuccess: false,
};

const DEFAULT_BACKEND_URL = "https://exply-rust.vercel.app";
const DEFAULT_SUPABASE_URL = "https://kogdylzgsncduzgpkkmq.supabase.co";
const DEFAULT_SUPABASE_PUBLISHABLE_KEY =
  "sb_publishable_XDYhrsACWNzTVI33AJS9IQ_2W1C6F0X";

const EMPTY_PROFILE_PAGE: ProfilePageState = {
  open: false,
  loading: false,
  errorMessage: null,
  selfLevel: "beginner",
  rpmUsed: 0,
  rpmLimit: 10,
  dailyUsed: 0,
  dailyLimit: 30,
  resetsInSeconds: 0,
  dailyResetsInSeconds: 0,
};

export class ExplyViewProvider implements vscode.WebviewViewProvider {
  public static readonly viewType = "exply.sidebar";

  private view?: vscode.WebviewView;
  private activeTab: TabId = "learn";
  private busy = false;
  private errorMessage: string | null = null;
  private authNotice: string | null = null;
  private health: HealthStatus = {
    state: "checking",
    aiConfigured: false,
    dbReachable: false,
    message: "Connecting to Exply...",
  };
  private learn: LearnState = { ...EMPTY_LEARN };
  private practice: PracticeState = { ...EMPTY_PRACTICE };
  private progress: ProgressState = { ...EMPTY_PROGRESS };
  private profilePage: ProfilePageState = { ...EMPTY_PROFILE_PAGE };
  private historyMenuOpen = false;
  private historyLoading = false;
  private historyError: string | null = null;
  private historySessions: ProgressSessionItem[] = [];
  private sessionConsentAccepted = false;
  private practiceRequestSeq = 0;
  private progressRequestSeq = 0;
  private usageRefreshInFlight = false;
  private startupAuthPromise?: Promise<[
    Awaited<ReturnType<SupabaseAuthClient["getSession"]>>,
    Awaited<ReturnType<SupabaseAuthClient["getRecoverySession"]>>
  ]>;
  private lastHasPythonSelection: boolean | null = null;
  private activeAbort?: AbortController;
  private explanationTargetUri: string | null = null;
  private lastFailedAction:
    | { kind: "explain" }
    | { kind: "mentor"; message: string; justExplain: boolean }
    | { kind: "debug"; source: "diagnostic" | "runtime"; errorText: string; line?: number }
    | { kind: "hint"; confirmFull: boolean }
    | null = null;

  private readonly auth: SupabaseAuthClient;
  private readonly backend: BackendClient;
  private readonly output: vscode.OutputChannel;
  private readonly annotations: InlineAnnotationManager;

  constructor(private readonly context: vscode.ExtensionContext) {
    this.output = vscode.window.createOutputChannel("Exply");
    this.annotations = new InlineAnnotationManager();
    context.subscriptions.push(this.output, this.annotations);
    setNodeHttpLogger((line) => this.output.appendLine(line));

    this.auth = new SupabaseAuthClient(
      context.secrets,
      () => {
        const cfg = vscode.workspace.getConfiguration("exply");
        return {
          supabaseUrl: cfg.get<string>("supabaseUrl", DEFAULT_SUPABASE_URL),
          publishableKey: cfg.get<string>(
            "supabasePublishableKey",
            DEFAULT_SUPABASE_PUBLISHABLE_KEY
          ),
          backendUrl: cfg.get<string>("backendUrl", DEFAULT_BACKEND_URL),
        };
      },
      nodeHttpFetch
    );

    this.backend = new BackendClient(
      () => {
        const cfg = vscode.workspace.getConfiguration("exply");
        return cfg.get<string>("backendUrl", DEFAULT_BACKEND_URL);
      },
      {
        getAccessToken: async () => (await this.auth.getSession())?.accessToken ?? null,
        refreshAccessToken: async () =>
          (await this.auth.refreshSession())?.accessToken ?? null,
      }
    );
  }

  public resolveWebviewView(webviewView: vscode.WebviewView): void {
    this.view = webviewView;
    webviewView.webview.options = {
      enableScripts: true,
      localResourceRoots: [
        vscode.Uri.joinPath(this.context.extensionUri, "dist"),
        vscode.Uri.joinPath(this.context.extensionUri, "media"),
      ],
    };

    webviewView.webview.onDidReceiveMessage(
      (raw: unknown) => {
        void this.handleMessage(raw);
      },
      undefined,
      this.context.subscriptions
    );

    this.context.subscriptions.push(
      vscode.window.onDidChangeTextEditorSelection(() => {
        const hasSelection = this.readActiveSelection().ok;
        if (hasSelection !== this.lastHasPythonSelection) {
          this.lastHasPythonSelection = hasSelection;
          void this.pushState();
        }
      }),
      vscode.window.onDidChangeActiveTextEditor(() => {
        const hasSelection = this.readActiveSelection().ok;
        const selectionChanged = hasSelection !== this.lastHasPythonSelection;
        this.lastHasPythonSelection = hasSelection;
        if (this.learn.debugMode) {
          this.learn = {
            ...this.learn,
            diagnostics: this.readActiveDiagnostics(),
          };
          void this.pushState();
        } else if (selectionChanged) {
          void this.pushState();
        }
      }),
      vscode.languages.onDidChangeDiagnostics(() => {
        if (this.learn.debugMode) {
          this.learn = {
            ...this.learn,
            diagnostics: this.readActiveDiagnostics(),
          };
          void this.pushState();
        }
      })
    );

    this.startupAuthPromise = Promise.all([
      this.auth.getSession(),
      this.auth.getRecoverySession(),
    ]);
    webviewView.webview.html = this.getHtmlForWebview(webviewView.webview);
  }

  public async openTab(tab: TabId): Promise<void> {
    this.activeTab = tab;
    this.profilePage = { ...this.profilePage, open: false };
    this.historyMenuOpen = false;
    await vscode.commands.executeCommand("exply.sidebar.focus");
    await this.pushState();
  }

  public async explainActiveSelection(): Promise<void> {
    await this.openTab("learn");
    const targetEditor = vscode.window.activeTextEditor;
    const result = this.readActiveSelection();
    if (!result.ok) {
      this.learn = {
        ...this.learn,
        errorMessage: result.message,
      };
      await this.pushState();
      return;
    }

    const session = await this.auth.getSession();
    if (!session) {
      this.errorMessage = "Sign in to explain code.";
      await this.pushState();
      return;
    }

    const rangeText =
      result.context.startLine === result.context.endLine
        ? `line ${result.context.startLine}`
        : `lines ${result.context.startLine} to ${result.context.endLine}`;
    this.learn = {
      sessionId: null,
      codeContext: result.context,
      messages: [
        {
          id: this.nextId(),
          role: "user",
          kind: "text",
          text: `Explain ${result.context.fileName} (${rangeText})`,
        },
      ],
      activeStepIndex: 0,
      annotationsVisible: true,
      hints: [],
      debugMode: false,
      diagnostics: [],
      loading: true,
      quotaMessage: null,
      errorMessage: null,
    };
    this.explanationTargetUri = targetEditor?.document.uri.toString() ?? null;
    this.annotations.clear();
    await this.pushState();

    const controller = new AbortController();
    this.activeAbort = controller;
    try {
      const resp = await this.backend.requestJson<{
        session_id: string;
        explanation: ExplainData | null;
        fallback: boolean;
        message?: string;
      }>("/v1/explain", {
        method: "POST",
        signal: controller.signal,
        body: JSON.stringify({
          code: result.context.code,
          start_line: result.context.startLine,
          file_name: result.context.fileName,
        }),
      });
      if (resp.fallback || !resp.explanation) {
        this.learn = {
          ...this.learn,
          sessionId: resp.session_id,
          loading: false,
          errorMessage:
            resp.message ?? "Exply couldn't generate an explanation this time. Please try again.",
        };
      } else {
        this.learn = {
          ...this.learn,
          sessionId: resp.session_id,
          activeStepIndex: 0,
          loading: false,
          messages: [
            ...this.learn.messages,
            {
              id: this.nextId(),
              role: "assistant",
              kind: "explanation",
              explanation: resp.explanation,
            },
          ],
        };
        this.syncActiveStepToEditor(0);
      }
      void this.refreshUsageIfProfileOpen();
    } catch (err) {
      if (controller.signal.aborted) {
        this.learn = { ...this.learn, loading: false };
      } else {
        this.lastFailedAction = { kind: "explain" };
        this.applyLearnError(err);
      }
    } finally {
      if (this.activeAbort === controller) {
        this.activeAbort = undefined;
      }
      await this.pushState();
    }
  }

  public async askActiveSelection(): Promise<void> {
    await this.openTab("learn");
    const result = this.readActiveSelection();
    if (!result.ok) {
      this.learn = {
        ...this.learn,
        errorMessage: result.message,
      };
      await this.pushState();
      return;
    }
    this.learn = {
      sessionId: null,
      codeContext: result.context,
      messages: [],
      activeStepIndex: 0,
      annotationsVisible: true,
      hints: [],
      debugMode: false,
      diagnostics: [],
      loading: false,
      quotaMessage: null,
      errorMessage: null,
    };
    this.explanationTargetUri = null;
    this.annotations.clear();
    await this.pushState();
  }

  public async debugActiveError(): Promise<void> {
    await this.openTab("learn");
    const diagnostics = this.readActiveDiagnostics();
    this.learn = {
      ...this.learn,
      debugMode: true,
      diagnostics,
      errorMessage: null,
      quotaMessage: null,
    };
    await this.pushState();
  }

  private readActiveDiagnostics(): DiagnosticItem[] {
    const editor = vscode.window.activeTextEditor;
    if (!editor || editor.document.languageId !== "python") {
      return [];
    }
    const raw = vscode.languages.getDiagnostics(editor.document.uri);
    return raw.slice(0, 12).map((diag) => ({
      line: diag.range.start.line + 1,
      severity:
        diag.severity === vscode.DiagnosticSeverity.Error
          ? "error"
          : diag.severity === vscode.DiagnosticSeverity.Warning
            ? "warning"
            : "info",
      message: sanitizeDiagnosticMessage(diag.message),
    }));
  }

  private async handleSubmitDebug(
    source: "diagnostic" | "runtime",
    errorText: string,
    explicitLine?: number
  ): Promise<void> {
    const session = await this.auth.getSession();
    if (!session) {
      this.errorMessage = "Sign in to debug errors.";
      await this.pushState();
      return;
    }

    const editor = vscode.window.activeTextEditor;
    const isPython = editor && editor.document.languageId === "python";
    const parsedLine = explicitLine ?? extractLineFromErrorText(errorText);
    const excerpt = isPython
      ? extractLineExcerpt(editor.document.getText(), parsedLine)
      : { codeExcerpt: "", excerptStartLine: 1 };

    const label = source === "diagnostic" ? "Editor diagnostic" : "Runtime error";
    // Start a fresh debug session so old explain messages or DB hints never collide (prevents 409).
    this.explanationTargetUri = null;
    this.annotations.clear();
    this.learn = {
      sessionId: null,
      codeContext: null,
      activeStepIndex: 0,
      annotationsVisible: false,
      debugMode: false,
      diagnostics: this.learn.diagnostics,
      loading: true,
      errorMessage: null,
      quotaMessage: null,
      hints: [],
      messages: [
        {
          id: this.nextId(),
          role: "user",
          kind: "text",
          text: `Debug (${label}): ${errorText.slice(0, 200)}`,
        },
      ],
    };
    await this.pushState();

    const controller = new AbortController();
    this.activeAbort = controller;
    try {
      const resp = await this.backend.requestJson<{
        session_id: string;
        source_label: "Editor diagnostic" | "Runtime error";
        diagnosis: DebugDiagnosis | null;
        fallback: boolean;
        message?: string;
      }>("/v1/debug", {
        method: "POST",
        signal: controller.signal,
        body: JSON.stringify({
          source,
          error_text: errorText,
          code_excerpt: excerpt.codeExcerpt,
          excerpt_start_line: excerpt.excerptStartLine,
        }),
      });
      if (resp.fallback || !resp.diagnosis) {
        this.learn = {
          ...this.learn,
          sessionId: resp.session_id,
          loading: false,
          errorMessage:
            resp.message ?? "Exply couldn't analyse this error right now. Please try again.",
        };
      } else {
        this.learn = {
          ...this.learn,
          sessionId: resp.session_id,
          loading: false,
          messages: [
            ...this.learn.messages,
            {
              id: this.nextId(),
              role: "assistant",
              kind: "debug",
              sourceLabel: resp.source_label,
              diagnosis: resp.diagnosis,
            },
          ],
        };
      }
      void this.refreshUsageIfProfileOpen();
    } catch (err) {
      if (controller.signal.aborted) {
        this.learn = { ...this.learn, loading: false };
      } else {
        this.lastFailedAction = { kind: "debug", source, errorText, line: explicitLine };
        this.applyLearnError(err);
      }
    } finally {
      if (this.activeAbort === controller) {
        this.activeAbort = undefined;
      }
      await this.pushState();
    }
  }

  private async handleRequestHint(confirmFull: boolean): Promise<void> {
    if (!this.learn.sessionId) {
      return;
    }
    const highest = this.learn.hints.reduce((max, h) => Math.max(max, h.level), 0);
    const expectedLevel = highest + 1;
    if (expectedLevel > 5) {
      return;
    }

    this.learn = {
      ...this.learn,
      loading: true,
      errorMessage: null,
      quotaMessage: null,
    };
    await this.pushState();

    const controller = new AbortController();
    this.activeAbort = controller;
    try {
      const resp = await this.backend.requestJson<{
        level: number;
        content: string;
        max_level: number;
      }>("/v1/hints", {
        method: "POST",
        signal: controller.signal,
        body: JSON.stringify({
          session_id: this.learn.sessionId,
          expected_level: expectedLevel,
          confirm_full: confirmFull,
        }),
      });
      this.learn = {
        ...this.learn,
        loading: false,
        hints: [
          ...this.learn.hints,
          { level: resp.level, content: resp.content },
        ],
      };
      void this.refreshUsageIfProfileOpen();
    } catch (err) {
      if (controller.signal.aborted) {
        this.learn = { ...this.learn, loading: false };
      } else {
        this.lastFailedAction = { kind: "hint", confirmFull };
        this.applyLearnError(err);
      }
    } finally {
      if (this.activeAbort === controller) {
        this.activeAbort = undefined;
      }
      await this.pushState();
    }
  }

  private async handleLoadExercise(
    conceptCode: string,
    exerciseType: string,
    source: "seed" | "generated"
  ): Promise<void> {
    const session = await this.auth.getSession();
    if (!session) {
      this.errorMessage = "Sign in to practice Python.";
      await this.pushState();
      return;
    }

    const seq = ++this.practiceRequestSeq;
    this.practice = {
      ...this.practice,
      selectedConcept: conceptCode,
      selectedType: exerciseType,
      source,
      loading: true,
      errorMessage: null,
    };
    await this.pushState();

    try {
      const resp = await this.backend.requestJson<{
        exercise: ExerciseItem;
        reason: string;
        fallback: boolean;
      }>("/v1/exercises", {
        method: "POST",
        body: JSON.stringify({
          concept_code: conceptCode || null,
          type: exerciseType || null,
          source,
          exclude_ids: this.practice.excludeIds.slice(-30),
        }),
      });
      if (seq !== this.practiceRequestSeq) {
        return;
      }
      this.practice = {
        ...this.practice,
        screen: "exercise",
        currentExercise: resp.exercise,
        attemptKey: crypto.randomUUID(),
        reason: resp.reason,
        fallback: resp.fallback,
        feedback: null,
        hints: [],
        excludeIds: [...this.practice.excludeIds, resp.exercise.id].slice(-30),
        loading: false,
        errorMessage: null,
      };
      if (source === "generated") {
        void this.refreshUsageIfProfileOpen();
      }
    } catch (err) {
      if (seq !== this.practiceRequestSeq) {
        return;
      }
      this.practice = {
        ...this.practice,
        loading: false,
        errorMessage: this.formatPracticeError(err, "Could not load exercise."),
      };
    } finally {
      if (seq === this.practiceRequestSeq) {
        await this.pushState();
      }
    }
  }

  private async handleSubmitAttempt(answer: string): Promise<void> {
    const ex = this.practice.currentExercise;
    if (!ex) {
      return;
    }
    const seq = ++this.practiceRequestSeq;
    const idempotencyKey = this.practice.attemptKey ?? crypto.randomUUID();
    this.practice = {
      ...this.practice,
      attemptKey: idempotencyKey,
      loading: true,
      errorMessage: null,
    };
    await this.pushState();

    try {
      const resp = await this.backend.requestJson<{
        attempt: {
          id: string;
          correct: boolean;
          score: number;
          evaluator: string;
          max_hint_level: number;
          feedback: {
            message?: string;
            explanation?: string;
            expected?: string | null;
            misconception_code?: string | null;
            checklist?: Array<{ item: string; met: boolean; reason: string }>;
            self_reported?: boolean;
          };
        };
        duplicate: boolean;
      }>(`/v1/exercises/${encodeURIComponent(ex.id)}/attempts`, {
        method: "POST",
        body: JSON.stringify({
          answer,
          idempotency_key: idempotencyKey,
        }),
      });
      if (seq !== this.practiceRequestSeq) {
        return;
      }
      const att = resp.attempt;
      this.practice = {
        ...this.practice,
        screen: "feedback",
        loading: false,
        feedback: {
          attemptId: att.id,
          correct: att.correct,
          score: Number(att.score),
          evaluator: att.evaluator,
          maxHintLevel: att.max_hint_level,
          duplicate: resp.duplicate,
          message: att.feedback.message ?? (att.correct ? "Correct." : "Not quite."),
          explanation: att.feedback.explanation,
          expected: att.feedback.expected,
          misconceptionCode: att.feedback.misconception_code,
          checklist: att.feedback.checklist,
          selfReported: att.feedback.self_reported,
        },
      };
    } catch (err) {
      if (seq !== this.practiceRequestSeq) {
        return;
      }
      this.practice = {
        ...this.practice,
        loading: false,
        errorMessage: this.formatPracticeError(err, "Could not submit answer."),
      };
    } finally {
      if (seq === this.practiceRequestSeq) {
        await this.pushState();
      }
    }
  }

  private async handleRequestExerciseHint(confirmFull: boolean): Promise<void> {
    const ex = this.practice.currentExercise;
    if (!ex) {
      return;
    }
    const highest = this.practice.hints.reduce((m, h) => Math.max(m, h.level), 0);
    const expectedLevel = highest + 1;
    if (expectedLevel > 5) {
      return;
    }

    const seq = ++this.practiceRequestSeq;
    this.practice = {
      ...this.practice,
      loading: true,
      errorMessage: null,
    };
    await this.pushState();

    try {
      const resp = await this.backend.requestJson<{
        level: number;
        content: string;
        max_level: number;
      }>("/v1/hints", {
        method: "POST",
        body: JSON.stringify({
          exercise_id: ex.id,
          expected_level: expectedLevel,
          confirm_full: confirmFull,
        }),
      });
      if (seq !== this.practiceRequestSeq) {
        return;
      }
      this.practice = {
        ...this.practice,
        loading: false,
        hints: [...this.practice.hints, { level: resp.level, content: resp.content }],
      };
      void this.refreshUsageIfProfileOpen();
    } catch (err) {
      if (seq !== this.practiceRequestSeq) {
        return;
      }
      this.practice = {
        ...this.practice,
        loading: false,
        errorMessage: this.formatPracticeError(err, "Could not load hint."),
      };
    } finally {
      if (seq === this.practiceRequestSeq) {
        await this.pushState();
      }
    }
  }

  private async handleLoadProgress(): Promise<void> {
    const session = await this.auth.getSession();
    if (!session) {
      this.errorMessage = "Sign in to view progress.";
      await this.pushState();
      return;
    }

    const seq = ++this.progressRequestSeq;
    this.progress = {
      ...this.progress,
      loading: true,
      errorMessage: null,
      deleteSuccess: false,
    };
    await this.pushState();

    try {
      const resp = await this.backend.requestJson<{
        summary: ProgressSummary;
        concepts: ProgressConcept[];
        misconceptions: ProgressMisconception[];
        recommendations: ProgressRecommendation[];
        history: ProgressAttemptItem[];
        sessions: ProgressSessionItem[];
      }>("/v1/progress", { method: "GET" });
      if (seq !== this.progressRequestSeq) {
        return;
      }
      this.progress = {
        ...this.progress,
        loaded: true,
        loading: false,
        errorMessage: null,
        summary: resp.summary,
        concepts: resp.concepts,
        misconceptions: resp.misconceptions,
        recommendations: resp.recommendations,
        history: resp.history,
        sessions: resp.sessions,
        deleteSuccess: false,
      };
    } catch (err) {
      if (seq !== this.progressRequestSeq) {
        return;
      }
      this.progress = {
        ...this.progress,
        loading: false,
        errorMessage:
          err instanceof Error ? err.message : "Could not load progress.",
      };
    } finally {
      if (seq === this.progressRequestSeq) {
        await this.pushState();
      }
    }
  }

  private async handleDisputeMisconception(code: string): Promise<void> {
    this.progress = {
      ...this.progress,
      loading: true,
      errorMessage: null,
    };
    await this.pushState();

    try {
      await this.backend.requestJson<{ misconception: ProgressMisconception }>(
        `/v1/misconceptions/${encodeURIComponent(code)}/dispute`,
        { method: "POST" }
      );
      await this.handleLoadProgress();
    } catch (err) {
      this.progress = {
        ...this.progress,
        loading: false,
        errorMessage:
          err instanceof Error ? err.message : "Could not dispute misconception.",
      };
      await this.pushState();
    }
  }

  private async handleDeleteMyData(confirm: string): Promise<void> {
    this.progress = {
      ...this.progress,
      loading: true,
      errorMessage: null,
      deleteSuccess: false,
    };
    await this.pushState();

    try {
      await this.backend.requestJson<void>("/v1/profile/data", {
        method: "DELETE",
        body: JSON.stringify({ confirm }),
      });
      this.annotations.clear();
      this.explanationTargetUri = null;
      this.learn = { ...EMPTY_LEARN };
      this.practice = { ...EMPTY_PRACTICE };
      this.progress = { ...EMPTY_PROGRESS, deleteSuccess: true };
      await this.pushState();
      await this.handleLoadProgress();
      this.progress = { ...this.progress, deleteSuccess: true };
    } catch (err) {
      this.progress = {
        ...this.progress,
        loading: false,
        errorMessage:
          err instanceof Error ? err.message : "Could not delete data.",
      };
    } finally {
      await this.pushState();
    }
  }

  private async handleRestoreSession(sessionId: string): Promise<void> {
    const session = await this.auth.getSession();
    if (!session) {
      this.errorMessage = "Sign in to restore a session.";
      await this.pushState();
      return;
    }

    const seq = ++this.progressRequestSeq;
    this.progress = {
      ...this.progress,
      loading: true,
      errorMessage: null,
    };
    await this.pushState();

    try {
      const resp = await this.backend.requestJson<{
        session: {
          id: string;
          kind: string;
          title: string;
          code_context: string | null;
        };
        messages: Array<{
          id: string;
          role: "user" | "assistant";
          content: Record<string, unknown>;
        }>;
      }>(`/v1/sessions/${encodeURIComponent(sessionId)}`, { method: "GET" });

      if (seq !== this.progressRequestSeq) {
        return;
      }

      const restoredMessages = resp.messages.map((m) => {
        const c = m.content || {};
        if (m.role === "user") {
          return {
            id: m.id,
            role: "user" as const,
            kind: "text" as const,
            text: typeof c.text === "string" ? c.text : "Previous message",
            skipTypewriter: true,
          };
        }
        if (Array.isArray(c.notes) && typeof c.summary === "string") {
          return {
            id: m.id,
            role: "assistant" as const,
            kind: "explanation" as const,
            explanation: c as unknown as ExplainData,
            skipTypewriter: true,
          };
        }
        if (typeof c.likely_cause === "string" && typeof c.meaning === "string") {
          return {
            id: m.id,
            role: "assistant" as const,
            kind: "debug" as const,
            sourceLabel:
              c.source_label === "Editor diagnostic"
                ? ("Editor diagnostic" as const)
                : ("Runtime error" as const),
            diagnosis: c as unknown as DebugDiagnosis,
            skipTypewriter: true,
          };
        }
        return {
          id: m.id,
          role: "assistant" as const,
          kind: "mentor" as const,
          text: typeof c.message === "string" ? c.message : "",
          move: (c.move === "question" ||
          c.move === "correct" ||
          c.move === "example" ||
          c.move === "explain"
            ? c.move
            : "explain") as "question" | "correct" | "example" | "explain",
          concepts: Array.isArray(c.concept_codes)
            ? (c.concept_codes as string[])
            : [],
          skipTypewriter: true,
        };
      });

      this.activeAbort?.abort();
      this.activeAbort = undefined;
      this.annotations.clear();
      this.explanationTargetUri = null;
      this.lastFailedAction = null;

      const codeText =
        typeof resp.session.code_context === "string" &&
        resp.session.code_context.trim().length > 0
          ? resp.session.code_context
          : null;
      const lineCount = codeText ? codeText.split(/\r?\n/).length : 0;

      this.learn = {
        sessionId: resp.session.id,
        codeContext: codeText
          ? {
              code: codeText,
              startLine: 1,
              endLine: Math.max(1, lineCount),
              fileName: resp.session.title.replace(/^Explain\s+/i, "") || "session",
            }
          : null,
        messages: restoredMessages,
        activeStepIndex: 0,
        annotationsVisible: false,
        hints: [],
        debugMode: false,
        diagnostics: [],
        loading: false,
        quotaMessage: null,
        errorMessage: null,
      };
      this.progress = { ...this.progress, loading: false, errorMessage: null };
      this.historyMenuOpen = false;
      this.activeTab = "learn";
    } catch (err) {
      if (seq !== this.progressRequestSeq) {
        return;
      }
      this.progress = {
        ...this.progress,
        loading: false,
        errorMessage:
          err instanceof Error ? err.message : "Could not restore session.",
      };
    } finally {
      if (seq === this.progressRequestSeq) {
        await this.pushState();
      }
    }
  }

  public async showLegalPicker(): Promise<void> {
    const picked = await vscode.window.showQuickPick(
      [
        {
          label: "$(law) Terms of Use",
          description: "Usage guidelines and terms",
          doc: "terms" as const,
        },
        {
          label: "$(shield) Privacy Policy",
          description: "How Exply handles your data",
          doc: "privacy" as const,
        },
      ],
      {
        title: "Exply: Terms & Privacy",
        placeHolder: "Choose a document to view",
      }
    );
    if (picked) {
      await this.openLegalDoc(picked.doc);
    }
  }

  public async openLegalDoc(doc: "terms" | "privacy"): Promise<void> {
    const filename = doc === "terms" ? "TERMS.md" : "PRIVACY.md";
    const docUri = vscode.Uri.joinPath(
      this.context.extensionUri,
      "..",
      "docs",
      filename
    );
    try {
      await vscode.commands.executeCommand("markdown.showPreview", docUri);
    } catch {
      await vscode.window.showTextDocument(docUri);
    }
  }

  public async showProfileAndUsage(): Promise<void> {
    const session = await this.auth.getSession();
    if (!session) {
      void vscode.window.showInformationMessage("Sign in to view your profile.");
      return;
    }

    this.historyMenuOpen = false;
    this.profilePage = {
      ...this.profilePage,
      open: true,
      loading: true,
      errorMessage: null,
    };
    await vscode.commands.executeCommand("exply.sidebar.focus");
    await this.pushState();

    try {
      const [profile, usage] = await Promise.all([
        this.backend.requestJson<{ self_level: string }>("/v1/profile", {
          method: "GET",
        }),
        this.backend.requestJson<{
          rpm_used: number;
          rpm_limit: number;
          daily_used: number;
          daily_limit: number;
          resets_in_seconds: number;
          daily_resets_in_seconds?: number;
        }>("/v1/usage", { method: "GET" }),
      ]);
      this.profilePage = {
        open: true,
        loading: false,
        errorMessage: null,
        selfLevel: profile.self_level || "beginner",
        rpmUsed: usage.rpm_used,
        rpmLimit: usage.rpm_limit,
        dailyUsed: usage.daily_used,
        dailyLimit: usage.daily_limit,
        resetsInSeconds: usage.resets_in_seconds,
        dailyResetsInSeconds: usage.daily_resets_in_seconds ?? 0,
      };
    } catch (err) {
      this.profilePage = {
        ...this.profilePage,
        open: true,
        loading: false,
        errorMessage:
          err instanceof Error ? err.message : "Could not load profile and usage.",
      };
    } finally {
      await this.pushState();
    }
  }

  public async showRecentChats(): Promise<void> {
    const session = await this.auth.getSession();
    if (!session) {
      void vscode.window.showInformationMessage("Sign in to view recent chats.");
      return;
    }

    if (this.historyMenuOpen && this.activeTab === "learn") {
      this.historyMenuOpen = false;
      await this.pushState();
      return;
    }

    this.activeTab = "learn";
    this.historyMenuOpen = true;
    this.historyLoading = true;
    this.historyError = null;
    await vscode.commands.executeCommand("exply.sidebar.focus");
    await this.pushState();

    try {
      const resp = await this.backend.requestJson<{
        sessions: ProgressSessionItem[];
      }>("/v1/progress", { method: "GET" });
      this.historySessions = resp.sessions ?? [];
      this.historyLoading = false;
    } catch (err) {
      this.historyLoading = false;
      this.historyError =
        err instanceof Error ? err.message : "Could not load recent chats.";
    } finally {
      await this.pushState();
    }
  }

  public async startNewChat(): Promise<void> {
    this.activeAbort?.abort();
    this.activeAbort = undefined;
    this.lastFailedAction = null;
    this.annotations.clear();
    this.explanationTargetUri = null;
    this.learn = { ...EMPTY_LEARN };
    await this.openTab("learn");
  }

  private async handleDeleteAccount(confirm: string): Promise<void> {
    this.profilePage = {
      ...this.profilePage,
      loading: true,
      errorMessage: null,
    };
    await this.pushState();

    try {
      await this.backend.requestJson<void>("/v1/profile/account", {
        method: "DELETE",
        body: JSON.stringify({ confirm }),
      });
      await this.signOut();
      void vscode.window.showInformationMessage("Your Exply account has been deleted.");
    } catch (err) {
      this.profilePage = {
        ...this.profilePage,
        loading: false,
        errorMessage:
          err instanceof Error ? err.message : "Could not delete account.",
      };
      await this.pushState();
    }
  }

  public async handleAuthCallback(uri: vscode.Uri): Promise<void> {
    if (!uri.path.includes("auth-callback")) {
      return;
    }
    this.busy = true;
    this.errorMessage = null;
    this.authNotice = null;
    this.sessionConsentAccepted = true;
    await vscode.commands.executeCommand("exply.sidebar.focus");
    await this.pushState();
    try {
      const kind = parseAuthCallbackType(uri);
      const queryParams = new URLSearchParams(uri.query);
      const fragmentParams = new URLSearchParams(uri.fragment);
      const hasPkceCode =
        Boolean(queryParams.get("code") || fragmentParams.get("code")) &&
        !fragmentParams.get("access_token");
      const isPendingPkceRecovery =
        kind === "oauth" &&
        hasPkceCode &&
        (await this.auth.hasPendingRecoveryPkce());

      if (kind === "recovery" || isPendingPkceRecovery) {
        await this.auth.completeRecoveryFromUri(uri);
        await this.updateSignedInContext(false);
        this.authNotice = "Set a new password for your account.";
      } else if (kind === "error") {
        await this.auth.clearRecoverySession();
        const errText =
          fragmentParams.get("error_description") ||
          queryParams.get("error_description") ||
          fragmentParams.get("error") ||
          queryParams.get("error") ||
          "Authentication link is invalid or has expired.";
        const lower = errText.toLowerCase();
        this.errorMessage =
          lower.includes("expired") || lower.includes("otp_expired")
            ? "This password reset link is invalid or has expired. Request a new reset link."
            : errText;
      } else {
        await this.auth.clearRecoverySession();
        await this.auth.completeOAuthFromUri(uri);
        await this.updateSignedInContext(true);
      }
    } catch (err) {
      this.errorMessage =
        err instanceof Error ? err.message : "Authentication failed.";
    } finally {
      this.busy = false;
      await this.pushState();
    }
  }

  public async signOut(): Promise<void> {
    await this.auth.clearRecoverySession();
    await this.auth.signOut();
    await this.updateSignedInContext(false);
    this.annotations.clear();
    this.explanationTargetUri = null;
    this.errorMessage = null;
    this.sessionConsentAccepted = true;
    this.practiceRequestSeq++;
    this.progressRequestSeq++;
    this.learn = { ...EMPTY_LEARN };
    this.practice = { ...EMPTY_PRACTICE };
    this.progress = { ...EMPTY_PROGRESS };
    this.profilePage = { ...EMPTY_PROFILE_PAGE };
    this.historyMenuOpen = false;
    await this.pushState();
  }

  public async refreshHealth(): Promise<void> {
    this.health = {
      state: "checking",
      aiConfigured: false,
      dbReachable: false,
      message: "Connecting to Exply...",
    };
    await this.pushState();
    this.health = await this.backend.checkHealth(5000);
    console.log("Exply: /health ->", this.health.state, this.health.message);
    await this.pushState();
  }

  private readActiveSelection() {
    const editor = vscode.window.activeTextEditor;
    if (!editor) {
      return validateSelection({
        languageId: "",
        isEmpty: true,
        text: "",
        startLine: 1,
        endLine: 1,
        fileName: "",
      });
    }
    const sel = editor.selection;
    return validateSelection({
      languageId: editor.document.languageId,
      isEmpty: sel.isEmpty,
      text: editor.document.getText(sel),
      startLine: sel.start.line + 1,
      endLine: sel.end.line + 1,
      fileName: editor.document.fileName,
    });
  }

  private async handleMentorTurn(message: string, justExplain: boolean): Promise<void> {
    const session = await this.auth.getSession();
    if (!session) {
      this.errorMessage = "Sign in to chat with Exply.";
      await this.pushState();
      return;
    }

    this.learn = {
      ...this.learn,
      loading: true,
      quotaMessage: null,
      errorMessage: null,
      messages: [
        ...this.learn.messages,
        { id: this.nextId(), role: "user", kind: "text", text: message },
      ],
    };
    await this.pushState();

    const controller = new AbortController();
    this.activeAbort = controller;
    try {
      const resp = await this.backend.requestJson<{
        session_id: string;
        move: "question" | "correct" | "example" | "explain";
        message: string;
        concepts: string[];
        fallback?: boolean;
      }>("/v1/mentor/turn", {
        method: "POST",
        signal: controller.signal,
        body: JSON.stringify({
          message,
          code: this.learn.sessionId ? undefined : this.learn.codeContext?.code,
          session_id: this.learn.sessionId ?? undefined,
          just_explain: justExplain,
        }),
      });
      this.learn = {
        ...this.learn,
        sessionId: resp.session_id,
        loading: false,
        messages: [
          ...this.learn.messages,
          {
            id: this.nextId(),
            role: "assistant",
            kind: "mentor",
            text: resp.message,
            move: resp.move,
            concepts: resp.concepts,
            fallback: resp.fallback,
          },
        ],
      };
      void this.refreshUsageIfProfileOpen();
    } catch (err) {
      if (controller.signal.aborted) {
        this.learn = { ...this.learn, loading: false };
      } else {
        this.lastFailedAction = { kind: "mentor", message, justExplain };
        this.applyLearnError(err);
      }
    } finally {
      if (this.activeAbort === controller) {
        this.activeAbort = undefined;
      }
      await this.pushState();
    }
  }

  private getLatestExplanationNotes() {
    for (let i = this.learn.messages.length - 1; i >= 0; i--) {
      const msg = this.learn.messages[i];
      if (msg.kind === "explanation" && msg.explanation) {
        return msg.explanation.notes;
      }
    }
    return [];
  }

  private syncActiveStepToEditor(requestedIndex: number): number {
    const notes = this.getLatestExplanationNotes();
    if (notes.length === 0) {
      this.annotations.clear();
      return 0;
    }
    const clamped = Math.max(0, Math.min(notes.length - 1, requestedIndex));
    const note = notes[clamped];

    if (!this.learn.annotationsVisible) {
      this.annotations.clear();
      return clamped;
    }

    let editor: vscode.TextEditor | undefined;
    if (this.explanationTargetUri) {
      editor = vscode.window.visibleTextEditors.find(
        (ed) => ed.document.uri.toString() === this.explanationTargetUri
      );
    }
    if (!editor && this.learn.codeContext?.fileName) {
      const targetName = this.learn.codeContext.fileName.toLowerCase();
      editor = vscode.window.visibleTextEditors.find(
        (ed) =>
          ed.document.languageId === "python" &&
          ed.document.fileName.toLowerCase().endsWith(targetName)
      );
    }
    if (!editor && vscode.window.activeTextEditor?.document.languageId === "python") {
      editor = vscode.window.activeTextEditor;
    }
    if (editor) {
      this.explanationTargetUri = editor.document.uri.toString();
      this.annotations.applyActiveStep(editor, note);
    }
    return clamped;
  }

  private async refreshUsageIfProfileOpen(): Promise<void> {
    if (!this.profilePage.open || this.usageRefreshInFlight) {
      return;
    }
    this.usageRefreshInFlight = true;
    try {
      const usage = await this.backend.requestJson<{
        rpm_used: number;
        rpm_limit: number;
        daily_used: number;
        daily_limit: number;
        resets_in_seconds: number;
        daily_resets_in_seconds?: number;
      }>("/v1/usage", { method: "GET" });
      if (!this.profilePage.open) {
        return;
      }
      this.profilePage = {
        ...this.profilePage,
        rpmUsed: usage.rpm_used,
        rpmLimit: usage.rpm_limit,
        dailyUsed: usage.daily_used,
        dailyLimit: usage.daily_limit,
        resetsInSeconds: usage.resets_in_seconds,
        dailyResetsInSeconds: usage.daily_resets_in_seconds ?? 0,
      };
      await this.pushState();
    } catch {
      // Non-blocking background refresh; keep existing displayed usage.
    } finally {
      this.usageRefreshInFlight = false;
    }
  }

  private formatPracticeError(err: unknown, fallback: string): string {
    if (err instanceof BackendApiError && err.status === 429) {
      void this.refreshUsageIfProfileOpen();
      return formatQuotaMessage(err.message, err.retryAfter);
    }
    return err instanceof Error ? err.message : fallback;
  }

  private applyLearnError(err: unknown): void {
    if (err instanceof BackendApiError && err.status === 429) {
      this.learn = {
        ...this.learn,
        loading: false,
        quotaMessage: formatQuotaMessage(err.message, err.retryAfter),
      };
      void this.refreshUsageIfProfileOpen();
      return;
    }
    this.learn = {
      ...this.learn,
      loading: false,
      errorMessage: err instanceof Error ? err.message : "Something went wrong. Please try again.",
    };
  }

  private nextId(): string {
    return crypto.randomBytes(6).toString("hex");
  }

  private async handleMessage(raw: unknown): Promise<void> {
    const msg = parseWebviewMessage(raw);
    if (!msg) {
      // Ignore malformed messages and log without payload content.
      console.warn("Exply: ignored malformed webview message");
      return;
    }

    switch (msg.type) {
      case "ready": {
        const pending =
          this.startupAuthPromise ??
          Promise.all([this.auth.getSession(), this.auth.getRecoverySession()]);
        this.startupAuthPromise = undefined;
        const [session, recoverySession] = await pending;
        void this.updateSignedInContext(session !== null);
        await this.pushState(msg.requestId, { session, recoverySession });
        void this.refreshHealth();
        return;
      }
      case "acceptConsent": {
        this.sessionConsentAccepted = true;
        this.errorMessage = null;
        await this.pushState(msg.requestId);
        return;
      }
      case "setTab": {
        this.activeTab = msg.payload.tab;
        this.historyMenuOpen = false;
        await this.pushState(msg.requestId);
        if (msg.payload.tab === "progress" && !this.progress.loaded && !this.progress.loading) {
          await this.handleLoadProgress();
        }
        return;
      }
      case "checkHealth": {
        await this.refreshHealth();
        return;
      }
      case "openSettings": {
        await vscode.commands.executeCommand(
          "workbench.action.openSettings",
          "exply"
        );
        return;
      }
      case "openDoc": {
        const filename = msg.payload.doc === "terms" ? "TERMS.md" : "PRIVACY.md";
        const docUri = vscode.Uri.joinPath(
          this.context.extensionUri,
          "docs",
          filename
        );
        try {
          await vscode.commands.executeCommand("markdown.showPreview", docUri);
        } catch {
          await vscode.window.showTextDocument(docUri);
        }
        return;
      }
      case "explainSelection": {
        await this.explainActiveSelection();
        return;
      }
      case "sendMentorMessage": {
        await this.handleMentorTurn(msg.payload.message, msg.payload.justExplain);
        return;
      }
      case "newLearnSession": {
        this.activeAbort?.abort();
        this.activeAbort = undefined;
        this.annotations.clear();
        this.explanationTargetUri = null;
        this.learn = { ...EMPTY_LEARN };
        await this.pushState(msg.requestId);
        return;
      }
      case "clearAnnotations": {
        this.annotations.clear();
        this.learn = { ...this.learn, annotationsVisible: false };
        await this.pushState(msg.requestId);
        return;
      }
      case "toggleAnnotations": {
        const nextVisible = !this.learn.annotationsVisible;
        this.learn = { ...this.learn, annotationsVisible: nextVisible };
        if (nextVisible) {
          this.syncActiveStepToEditor(this.learn.activeStepIndex);
        } else {
          this.annotations.clear();
        }
        await this.pushState(msg.requestId);
        return;
      }
      case "setWalkthroughStep": {
        const clamped = this.syncActiveStepToEditor(msg.payload.stepIndex);
        this.learn = { ...this.learn, activeStepIndex: clamped };
        await this.pushState(msg.requestId);
        return;
      }
      case "openDebug": {
        await this.debugActiveError();
        return;
      }
      case "closeDebug": {
        this.learn = { ...this.learn, debugMode: false };
        await this.pushState(msg.requestId);
        return;
      }
      case "submitDebug": {
        await this.handleSubmitDebug(
          msg.payload.source,
          msg.payload.errorText,
          msg.payload.line
        );
        return;
      }
      case "requestHint": {
        await this.handleRequestHint(msg.payload.confirmFull);
        return;
      }
      case "loadExercise": {
        await this.handleLoadExercise(
          msg.payload.conceptCode,
          msg.payload.exerciseType,
          msg.payload.source
        );
        return;
      }
      case "submitAttempt": {
        await this.handleSubmitAttempt(msg.payload.answer);
        return;
      }
      case "requestExerciseHint": {
        await this.handleRequestExerciseHint(msg.payload.confirmFull);
        return;
      }
      case "resetPractice": {
        this.practiceRequestSeq++;
        this.practice = {
          ...EMPTY_PRACTICE,
          selectedConcept: this.practice.selectedConcept,
          selectedType: this.practice.selectedType,
          source: this.practice.source,
          excludeIds: this.practice.excludeIds,
        };
        await this.pushState(msg.requestId);
        return;
      }
      case "loadProgress": {
        await this.handleLoadProgress();
        return;
      }
      case "disputeMisconception": {
        await this.handleDisputeMisconception(msg.payload.code);
        return;
      }
      case "practiceRecommended": {
        this.practiceRequestSeq++;
        this.practice = {
          ...EMPTY_PRACTICE,
          selectedConcept: msg.payload.conceptCode,
          selectedType: "",
          source: this.practice.source,
          excludeIds: this.practice.excludeIds,
        };
        this.activeTab = "practice";
        await this.pushState(msg.requestId);
        return;
      }
      case "deleteMyData": {
        await this.handleDeleteMyData(msg.payload.confirm);
        return;
      }
      case "restoreSession": {
        await this.handleRestoreSession(msg.payload.sessionId);
        return;
      }
      case "openRecentChats": {
        await this.showRecentChats();
        return;
      }
      case "closeHistoryMenu": {
        this.historyMenuOpen = false;
        await this.pushState(msg.requestId);
        return;
      }
      case "refreshProfile": {
        await this.showProfileAndUsage();
        return;
      }
      case "closeProfile": {
        this.profilePage = { ...this.profilePage, open: false };
        await this.pushState(msg.requestId);
        return;
      }
      case "openAllHistory": {
        this.historyMenuOpen = false;
        this.profilePage = { ...this.profilePage, open: false };
        this.progress = { ...this.progress, section: "history" };
        this.activeTab = "progress";
        await this.pushState(msg.requestId);
        if (!this.progress.loaded && !this.progress.loading) {
          await this.handleLoadProgress();
        }
        return;
      }
      case "deleteAccount": {
        await this.handleDeleteAccount(msg.payload.confirm);
        return;
      }
      case "cancelRequest": {
        this.activeAbort?.abort();
        this.activeAbort = undefined;
        this.learn = { ...this.learn, loading: false };
        await this.pushState(msg.requestId);
        return;
      }
      case "retryLastRequest": {
        const action = this.lastFailedAction;
        this.lastFailedAction = null;
        if (!action) {
          if (this.readActiveSelection().ok) {
            await this.explainActiveSelection();
          }
          return;
        }
        if (action.kind === "explain") {
          await this.explainActiveSelection();
        } else if (action.kind === "mentor") {
          this.learn = {
            ...this.learn,
            messages: this.learn.messages.slice(0, -1),
          };
          await this.handleMentorTurn(action.message, action.justExplain);
        } else if (action.kind === "debug") {
          await this.handleSubmitDebug(action.source, action.errorText, action.line);
        } else if (action.kind === "hint") {
          await this.handleRequestHint(action.confirmFull);
        }
        return;
      }
      case "signOut": {
        await this.signOut();
        return;
      }
      case "signIn": {
        this.busy = true;
        this.errorMessage = null;
        this.authNotice = null;
        await this.pushState(msg.requestId);
        try {
          await this.auth.signIn(msg.payload.email, msg.payload.password);
          await this.updateSignedInContext(true);
        } catch (err) {
          this.errorMessage =
            err instanceof Error ? err.message : "Could not sign in.";
        } finally {
          this.busy = false;
          await this.pushState(msg.requestId);
        }
        return;
      }
      case "signUp": {
        this.busy = true;
        this.errorMessage = null;
        this.authNotice = null;
        await this.pushState(msg.requestId);
        try {
          const redirectUri = `${vscode.env.uriScheme}://exply-local.exply/auth-callback`;
          const result = await this.auth.signUp(
            msg.payload.email,
            msg.payload.password,
            redirectUri
          );
          if (result.needsConfirmation) {
            await this.updateSignedInContext(false);
            this.authNotice =
              "Account created. Please check your email to verify your account before signing in.";
          } else {
            await this.updateSignedInContext(true);
          }
        } catch (err) {
          this.errorMessage =
            err instanceof Error ? err.message : "Couldn't create your account right now. Please try again.";
        } finally {
          this.busy = false;
          await this.pushState(msg.requestId);
        }
        return;
      }
      case "signInWithGoogle": {
        this.errorMessage = null;
        this.authNotice = null;
        try {
          await this.auth.clearRecoverySession();
          const redirectUri = `${vscode.env.uriScheme}://exply-local.exply/auth-callback`;
          const oauthUrl = this.auth.getGoogleOAuthUrl(redirectUri);
          this.authNotice = "Complete Google sign-in in your browser.";
          await this.pushState(msg.requestId);
          await vscode.env.openExternal(vscode.Uri.parse(oauthUrl));
        } catch (err) {
          this.errorMessage =
            err instanceof Error ? err.message : "Could not start Google sign-in.";
          await this.pushState(msg.requestId);
        }
        return;
      }
      case "resetPassword": {
        this.busy = true;
        this.errorMessage = null;
        this.authNotice = null;
        await this.pushState(msg.requestId);
        try {
          const redirectUri = `${vscode.env.uriScheme}://exply-local.exply/auth-callback`;
          await this.auth.resetPassword(msg.payload.email, redirectUri);
          this.authNotice = "A password reset link has been sent to your email.";
        } catch (err) {
          this.errorMessage =
            err instanceof Error ? err.message : "Could not send reset link.";
        } finally {
          this.busy = false;
          await this.pushState(msg.requestId);
        }
        return;
      }
      case "updatePassword": {
        this.busy = true;
        this.errorMessage = null;
        this.authNotice = null;
        await this.pushState(msg.requestId);
        try {
          if (!msg.payload.password || !msg.payload.confirmPassword) {
            throw new Error("Please enter and confirm your new password.");
          }
          if (msg.payload.password.length < 6) {
            throw new Error("Password must be at least 6 characters.");
          }
          if (msg.payload.password !== msg.payload.confirmPassword) {
            throw new Error("Passwords do not match.");
          }
          await this.auth.updatePasswordWithRecovery(msg.payload.password);
          await this.updateSignedInContext(false);
          this.authNotice = "Password updated. Sign in with your new password.";
        } catch (err) {
          this.errorMessage =
            err instanceof Error ? err.message : "Could not update password.";
        } finally {
          this.busy = false;
          await this.pushState(msg.requestId);
        }
        return;
      }
      case "cancelRecovery": {
        await this.auth.clearRecoverySession();
        this.errorMessage = null;
        this.authNotice = null;
        await this.pushState(msg.requestId);
        return;
      }
    }
  }

  private async updateSignedInContext(signedIn: boolean): Promise<void> {
    await vscode.commands.executeCommand(
      "setContext",
      "exply.signedIn",
      signedIn
    );
  }

  private async pushState(
    requestId = "state",
    preloaded?: {
      session: Awaited<ReturnType<SupabaseAuthClient["getSession"]>>;
      recoverySession: Awaited<ReturnType<SupabaseAuthClient["getRecoverySession"]>>;
    }
  ): Promise<void> {
    if (!this.view) {
      return;
    }
    void vscode.commands.executeCommand(
      "setContext",
      "exply.activeTab",
      this.activeTab
    );
    const [session, recoverySession] = preloaded
      ? [preloaded.session, preloaded.recoverySession]
      : await Promise.all([
          this.auth.getSession(),
          this.auth.getRecoverySession(),
        ]);
    const consentAccepted = this.sessionConsentAccepted || session !== null;
    const selectionCheck = this.readActiveSelection();
    this.lastHasPythonSelection = selectionCheck.ok;
    const snapshot: AppSnapshot = {
      consentAccepted,
      activeTab: this.activeTab,
      auth: {
        signedIn: session !== null,
        email: session?.email ?? null,
        configured: this.auth.isConfigured(),
        recoveryPending: recoverySession !== null,
      },
      health: this.health,
      learn: this.learn,
      practice: this.practice,
      progress: this.progress,
      profilePage: this.profilePage,
      historyMenuOpen: this.historyMenuOpen,
      historyLoading: this.historyLoading,
      historyError: this.historyError,
      historySessions: this.historySessions,
      hasPythonSelection: selectionCheck.ok,
      errorMessage: this.errorMessage,
      authNotice: this.authNotice,
      busy: this.busy,
    };

    const outgoing: ExtensionToWebviewMessage = {
      type: "state",
      requestId,
      payload: snapshot,
    };
    await this.view.webview.postMessage(outgoing);
  }

  private getHtmlForWebview(webview: vscode.Webview): string {
    const nonce = crypto.randomBytes(16).toString("hex");
    const scriptUri = webview.asWebviewUri(
      vscode.Uri.joinPath(this.context.extensionUri, "dist", "webview.js")
    );
    const styleUri = webview.asWebviewUri(
      vscode.Uri.joinPath(this.context.extensionUri, "dist", "webview.css")
    );

    const csp = [
      "default-src 'none'",
      `style-src ${webview.cspSource}`,
      `script-src 'nonce-${nonce}'`,
      `img-src ${webview.cspSource} data:`,
      `font-src ${webview.cspSource}`,
    ].join("; ");

    return `<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta http-equiv="Content-Security-Policy" content="${csp}" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Exply</title>
  <link rel="stylesheet" href="${styleUri}" />
</head>
<body>
  <div id="root">
    <main class="app app-loading" aria-busy="true" aria-label="Loading Exply">
      <svg viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg" class="app-loading-logo" style="color: var(--tk-accent);" role="img" aria-label="Exply">
        <path d="M19.6 4.1C17.4 2.5 13.7 2.2 10.2 3.2C6.9 4.1 4.6 5.8 4.4 7.3C4.3 8.1 5.0 8.6 5.9 8.7C6.8 8.8 7.5 8.2 8.7 7.6C10.5 6.7 13.0 6.1 15.8 5.8C17.6 5.6 18.9 5.0 19.6 4.1Z" fill="currentColor"/>
        <path d="M4.4 19.9C6.6 21.5 10.3 21.8 13.8 20.8C17.1 19.9 19.4 18.2 19.6 16.7C19.7 15.9 19.0 15.4 18.1 15.3C17.2 15.2 16.5 15.8 15.3 16.4C13.5 17.3 11.0 17.9 8.2 18.2C6.4 18.4 5.1 19.0 4.4 19.9Z" fill="currentColor"/>
        <path d="M8.8 9.6L6.2 12L8.8 14.4" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"/>
        <path d="M15.2 9.6L17.8 12L15.2 14.4" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"/>
        <path d="M13.25 8.9L10.75 15.1" stroke="currentColor" stroke-width="1.85" stroke-linecap="round"/>
      </svg>
    </main>
  </div>
  <script nonce="${nonce}" src="${scriptUri}"></script>
</body>
</html>`;
  }
}
