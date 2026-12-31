import { type FormEvent, useEffect, useRef, useState } from "react";
import { PracticeView } from "./PracticeView";
import { ProfileView } from "./ProfileView";
import { ProgressView } from "./ProgressView";
import type {
  AppSnapshot,
  ExtensionToWebviewMessage,
  LearnMessageItem,
  TabId,
  WebviewToExtensionMessage,
} from "../shared/messages";

interface VsCodeApi {
  postMessage(message: WebviewToExtensionMessage): void;
}

declare function acquireVsCodeApi(): VsCodeApi;

const vscodeApi = acquireVsCodeApi();

function ExplyLogo({ className }: { className?: string }) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      className={className}
      style={{ color: "var(--tk-accent)" }}
      role="img"
      aria-label="Exply logo"
    >
      {/* Symmetric upper tapered ribbon */}
      <path
        d="M19.6 4.1C17.4 2.5 13.7 2.2 10.2 3.2C6.9 4.1 4.6 5.8 4.4 7.3C4.3 8.1 5.0 8.6 5.9 8.7C6.8 8.8 7.5 8.2 8.7 7.6C10.5 6.7 13.0 6.1 15.8 5.8C17.6 5.6 18.9 5.0 19.6 4.1Z"
        fill="currentColor"
      />
      {/* Symmetric lower tapered ribbon (180-degree optical mirror) */}
      <path
        d="M4.4 19.9C6.6 21.5 10.3 21.8 13.8 20.8C17.1 19.9 19.4 18.2 19.6 16.7C19.7 15.9 19.0 15.4 18.1 15.3C17.2 15.2 16.5 15.8 15.3 16.4C13.5 17.3 11.0 17.9 8.2 18.2C6.4 18.4 5.1 19.0 4.4 19.9Z"
        fill="currentColor"
      />
      {/* Crisp centered </> mark */}
      <path
        d="M8.8 9.6L6.2 12L8.8 14.4"
        stroke="currentColor"
        strokeWidth="1.9"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      <path
        d="M15.2 9.6L17.8 12L15.2 14.4"
        stroke="currentColor"
        strokeWidth="1.9"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      <path
        d="M13.25 8.9L10.75 15.1"
        stroke="currentColor"
        strokeWidth="1.85"
        strokeLinecap="round"
      />
    </svg>
  );
}

function send(
  type: WebviewToExtensionMessage["type"],
  payload: Record<string, unknown> = {}
): void {
  const requestId = `${Date.now()}-${Math.random().toString(16).slice(2, 8)}`;
  vscodeApi.postMessage({ type, requestId, payload } as WebviewToExtensionMessage);
}

const INITIAL_STATE: AppSnapshot = {
  consentAccepted: false,
  activeTab: "learn",
  auth: {
    signedIn: false,
    email: null,
    configured: false,
    recoveryPending: false,
  },
  health: {
    state: "checking",
    aiConfigured: false,
    dbReachable: false,
    message: "Connecting to Exply...",
  },
  learn: {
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
  },
  practice: {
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
  },
  progress: {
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
  },
  profilePage: {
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
  },
  historyMenuOpen: false,
  historyLoading: false,
  historyError: null,
  historySessions: [],
  hasPythonSelection: false,
  errorMessage: null,
  authNotice: null,
  busy: false,
};

const typedMessageIds = new Set<string>();

function prefersReducedMotion(): boolean {
  return (
    typeof window !== "undefined" &&
    typeof window.matchMedia === "function" &&
    window.matchMedia("(prefers-reduced-motion: reduce)").matches
  );
}

function scrollIfAtBottom(): void {
  const scrollContainer = document.querySelector(".learn-content");
  const el = scrollContainer || document.scrollingElement || document.documentElement;
  if (!el) {
    return;
  }
  const distanceFromBottom = el.scrollHeight - el.scrollTop - el.clientHeight;
  if (distanceFromBottom < 80) {
    el.scrollTop = el.scrollHeight;
  }
}

function splitAtCurrentWord(
  text: string,
  visibleCount: number
): { shown: string; currentWordRest: string } {
  const shown = text.slice(0, visibleCount);
  if (visibleCount >= text.length) {
    return { shown, currentWordRest: "" };
  }
  // Keep the remainder of the current word invisible to prevent mid-word line hops.
  let end = visibleCount;
  while (end < text.length && !/\s/.test(text[end])) {
    end++;
  }
  return {
    shown,
    currentWordRest: text.slice(visibleCount, end),
  };
}

function TypewriterText({
  id,
  text,
  className,
  onDone,
}: {
  id: string;
  text: string;
  className?: string;
  onDone?: () => void;
}) {
  const alreadyTyped = typedMessageIds.has(id);
  const reduced = prefersReducedMotion();
  const shouldAnimate = !alreadyTyped && !reduced && text.length > 0;
  const [visibleCount, setVisibleCount] = useState(
    shouldAnimate ? 0 : text.length
  );
  const doneCalledRef = useRef(false);
  const onDoneRef = useRef(onDone);
  onDoneRef.current = onDone;

  const finishNow = () => {
    typedMessageIds.add(id);
    setVisibleCount(text.length);
    if (!doneCalledRef.current) {
      doneCalledRef.current = true;
      onDoneRef.current?.();
    }
  };

  useEffect(() => {
    doneCalledRef.current = false;
    if (!shouldAnimate) {
      typedMessageIds.add(id);
      setVisibleCount(text.length);
      if (!doneCalledRef.current) {
        doneCalledRef.current = true;
        onDoneRef.current?.();
      }
      return;
    }
    let count = 0;
    let timer: number | undefined;
    const tick = () => {
      count = Math.min(text.length, count + 1);
      setVisibleCount(count);
      scrollIfAtBottom();
      if (count >= text.length) {
        typedMessageIds.add(id);
        if (!doneCalledRef.current) {
          doneCalledRef.current = true;
          onDoneRef.current?.();
        }
        return;
      }
      const ch = text[count - 1];
      const nextCh = text[count];
      const isSentenceEnd =
        (ch === "." || ch === "!" || ch === "?") &&
        (nextCh === " " || nextCh === "\n");
      // ~35 chars/sec (~28ms), with a short pause after full stops.
      const delay = isSentenceEnd ? 220 : 28;
      timer = window.setTimeout(tick, delay);
    };
    timer = window.setTimeout(tick, 28);
    return () => {
      if (timer !== undefined) {
        window.clearTimeout(timer);
      }
    };
  }, [id, text, shouldAnimate]);

  const { shown, currentWordRest } = splitAtCurrentWord(text, visibleCount);
  const isTyping = visibleCount < text.length;

  return (
    <p
      className={`${className ?? ""}${isTyping ? " tw-clickable" : ""}`}
      onClick={isTyping ? finishNow : undefined}
      title={isTyping ? "Click to show full text" : undefined}
    >
      <span className="sr-only">{text}</span>
      <span aria-hidden="true">
        {shown}
        {currentWordRest && <span className="tw-ghost">{currentWordRest}</span>}
      </span>
    </p>
  );
}

function GrowingBox({
  className,
  children,
}: {
  className?: string;
  children: React.ReactNode;
}) {
  const innerRef = useRef<HTMLDivElement | null>(null);
  const [height, setHeight] = useState<number | "auto">("auto");
  const settleTimerRef = useRef<number | undefined>(undefined);

  useEffect(() => {
    const inner = innerRef.current;
    if (!inner || prefersReducedMotion() || typeof ResizeObserver === "undefined") {
      setHeight("auto");
      return;
    }
    let lastHeight = inner.scrollHeight;
    let mounted = false;
    const ro = new ResizeObserver(() => {
      const nextHeight = inner.scrollHeight;
      if (!mounted) {
        mounted = true;
        lastHeight = nextHeight;
        return;
      }
      if (nextHeight === lastHeight) {
        return;
      }
      lastHeight = nextHeight;
      setHeight(nextHeight);
      if (settleTimerRef.current !== undefined) {
        window.clearTimeout(settleTimerRef.current);
      }
      // After the 150ms height ease finishes, switch to auto so nothing can ever clip.
      settleTimerRef.current = window.setTimeout(() => {
        setHeight("auto");
      }, 180);
    });
    ro.observe(inner);
    return () => {
      ro.disconnect();
      if (settleTimerRef.current !== undefined) {
        window.clearTimeout(settleTimerRef.current);
      }
    };
  }, []);

  return (
    <div
      className={`growing-box ${className ?? ""}`}
      style={height === "auto" ? undefined : { height: `${height}px` }}
    >
      <div ref={innerRef} className="growing-box-inner">
        {children}
      </div>
    </div>
  );
}

function EyeIcon({ visible }: { visible: boolean }) {
  return visible ? (
    <svg width="13" height="13" viewBox="0 0 16 16" fill="none" aria-hidden="true">
      <path
        d="M1.5 8C2.9 5.1 5.3 3.5 8 3.5C10.7 3.5 13.1 5.1 14.5 8C13.1 10.9 10.7 12.5 8 12.5C5.3 12.5 2.9 10.9 1.5 8Z"
        stroke="currentColor"
        strokeWidth="1.2"
      />
      <circle cx="8" cy="8" r="2" stroke="currentColor" strokeWidth="1.2" />
    </svg>
  ) : (
    <svg width="13" height="13" viewBox="0 0 16 16" fill="none" aria-hidden="true">
      <path
        d="M1.5 8C2.9 5.1 5.3 3.5 8 3.5C10.7 3.5 13.1 5.1 14.5 8C13.1 10.9 10.7 12.5 8 12.5C5.3 12.5 2.9 10.9 1.5 8Z"
        stroke="currentColor"
        strokeWidth="1.2"
      />
      <path d="M2.5 2.5L13.5 13.5" stroke="currentColor" strokeWidth="1.2" strokeLinecap="round" />
    </svg>
  );
}

export function App() {
  const [state, setState] = useState<AppSnapshot>(INITIAL_STATE);
  const [hydrated, setHydrated] = useState(false);
  const [authMode, setAuthMode] = useState<"signin" | "signup" | "forgot">("signin");
  const [newPassword, setNewPassword] = useState("");
  const [confirmNewPassword, setConfirmNewPassword] = useState("");
  const [showNewPassword, setShowNewPassword] = useState(false);
  const [showConfirmNewPassword, setShowConfirmNewPassword] = useState(false);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [showConfirmPassword, setShowConfirmPassword] = useState(false);
  const [localAuthError, setLocalAuthError] = useState<string | null>(null);
  const [forgotSubmitted, setForgotSubmitted] = useState(false);
  const [draft, setDraft] = useState("");
  const [agreeChecked, setAgreeChecked] = useState(false);
  const [whyExpanded, setWhyExpanded] = useState(false);
  const [expandedPreventionIds, setExpandedPreventionIds] = useState<Set<string>>(
    () => new Set()
  );
  const [answeringCheck, setAnsweringCheck] = useState(false);
  const [tracebackDraft, setTracebackDraft] = useState("");
  const [showTracebackExample, setShowTracebackExample] = useState(false);
  const [confirmLevel5, setConfirmLevel5] = useState(false);
  const [revealedIds, setRevealedIds] = useState<Set<string>>(() => new Set());
  const [slowLoading, setSlowLoading] = useState(false);
  const [cancelled, setCancelled] = useState(false);
  const inputRef = useRef<HTMLTextAreaElement | null>(null);
  const learnScrollRef = useRef<HTMLDivElement | null>(null);
  const [showScrollDown, setShowScrollDown] = useState(false);

  const markRevealed = (id: string) => {
    setRevealedIds((prev) => {
      if (prev.has(id)) {
        return prev;
      }
      const next = new Set(prev);
      next.add(id);
      return next;
    });
  };

  useEffect(() => {
    const onMessage = (event: MessageEvent<ExtensionToWebviewMessage>) => {
      const msg = event.data;
      if (msg && msg.type === "state" && msg.payload) {
        setState(msg.payload);
        setHydrated(true);
      }
    };
    window.addEventListener("message", onMessage);
    send("ready");
    return () => window.removeEventListener("message", onMessage);
  }, []);

  // 5-second timeout fallback so the UI never stays stuck on "checking".
  useEffect(() => {
    if (state.health.state !== "checking") {
      return;
    }
    const timer = window.setTimeout(() => {
      setState((prev) =>
        prev.health.state === "checking"
          ? {
              ...prev,
              health: {
                state: "disconnected",
                aiConfigured: false,
                dbReachable: false,
                message: "Can't connect to Exply",
              },
            }
          : prev
      );
    }, 5000);
    return () => window.clearTimeout(timer);
  }, [state.health.state]);

  // Reset "Why?" collapse whenever the active walkthrough step changes.
  useEffect(() => {
    setWhyExpanded(false);
  }, [state.learn.activeStepIndex, state.learn.sessionId]);

  useEffect(() => {
    setAnsweringCheck(false);
    setConfirmLevel5(false);
    setExpandedPreventionIds(new Set());
  }, [state.learn.sessionId]);

  // Show a notice if an AI request takes longer than 10 seconds.
  useEffect(() => {
    if (!state.learn.loading) {
      setSlowLoading(false);
      return;
    }
    setCancelled(false);
    const timer = window.setTimeout(() => setSlowLoading(true), 10000);
    return () => window.clearTimeout(timer);
  }, [state.learn.loading]);

  useEffect(() => {
    const el = inputRef.current;
    if (!el) {
      return;
    }
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 140)}px`;
  }, [draft]);

  const updateScrollDownVisibility = () => {
    const el = learnScrollRef.current;
    if (!el) {
      setShowScrollDown(false);
      return;
    }
    const distanceFromBottom = el.scrollHeight - el.scrollTop - el.clientHeight;
    setShowScrollDown(distanceFromBottom > 72);
  };

  useEffect(() => {
    const el = learnScrollRef.current;
    if (!el || state.activeTab !== "learn") {
      return;
    }
    const distanceFromBottom = el.scrollHeight - el.scrollTop - el.clientHeight;
    const lastMsg = state.learn.messages[state.learn.messages.length - 1];
    const shouldForceScroll = lastMsg?.role === "user" || state.learn.loading;
    if (shouldForceScroll || distanceFromBottom < 120) {
      el.scrollTo({
        top: el.scrollHeight,
        behavior: prefersReducedMotion() ? "auto" : "smooth",
      });
      setShowScrollDown(false);
    } else {
      setShowScrollDown(true);
    }
  }, [state.learn.messages.length, state.learn.loading, state.activeTab]);

  useEffect(() => {
    if (!state.historyMenuOpen) {
      return;
    }
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        send("closeHistoryMenu");
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [state.historyMenuOpen]);

  const scrollLearnToBottom = () => {
    const el = learnScrollRef.current;
    if (!el) {
      return;
    }
    el.scrollTo({
      top: el.scrollHeight,
      behavior: prefersReducedMotion() ? "auto" : "smooth",
    });
    setShowScrollDown(false);
  };

  useEffect(() => {
    if (!state.auth.recoveryPending) {
      setNewPassword("");
      setConfirmNewPassword("");
    }
  }, [state.auth.recoveryPending]);

  const handleRecoverySubmit = (event: FormEvent) => {
    event.preventDefault();
    setLocalAuthError(null);
    if (!newPassword || !confirmNewPassword) {
      setLocalAuthError("Please enter and confirm your new password.");
      return;
    }
    if (newPassword.length < 6) {
      setLocalAuthError("Password must be at least 6 characters.");
      return;
    }
    if (newPassword !== confirmNewPassword) {
      setLocalAuthError("Passwords do not match.");
      return;
    }
    send("updatePassword", {
      password: newPassword,
      confirmPassword: confirmNewPassword,
    });
  };

  const handleAuthSubmit = (event: FormEvent) => {
    event.preventDefault();
    setLocalAuthError(null);
    if (!email.trim()) {
      return;
    }
    if (authMode === "forgot") {
      setForgotSubmitted(true);
      send("resetPassword", { email: email.trim() });
      return;
    }
    if (!password) {
      return;
    }
    if (authMode === "signup") {
      if (password !== confirmPassword) {
        setLocalAuthError("Passwords do not match.");
        return;
      }
      send("signUp", { email: email.trim(), password });
      return;
    }
    send("signIn", { email: email.trim(), password });
  };

  const handleRetryHealth = () => {
    setState((prev) => ({
      ...prev,
      health: {
        state: "checking",
        aiConfigured: false,
        dbReachable: false,
        message: "Connecting to Exply...",
      },
    }));
    send("checkHealth");
  };

  const handleSendMessage = (event: FormEvent) => {
    event.preventDefault();
    const trimmed = draft.trim();
    if (!trimmed || state.learn.loading) {
      return;
    }
    setCancelled(false);
    setAnsweringCheck(false);
    send("sendMentorMessage", { message: trimmed, justExplain: false });
    setDraft("");
  };

  const handleKeyDown = (event: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      handleSendMessage(event);
    }
  };

  const handleJustExplain = () => {
    if (state.learn.loading) {
      return;
    }
    setCancelled(false);
    const message = draft.trim() || "Please explain this directly.";
    send("sendMentorMessage", { message, justExplain: true });
    setDraft("");
  };

  const handleCancel = () => {
    setCancelled(true);
    send("cancelRequest");
  };

  const handleNewSession = () => {
    setCancelled(false);
    setAnsweringCheck(false);
    setConfirmLevel5(false);
    setShowTracebackExample(false);
    setDraft("");
    send("newLearnSession");
  };

  const handleCloseDebug = () => {
    setTracebackDraft("");
    setShowTracebackExample(false);
    setConfirmLevel5(false);
    send("closeDebug");
  };

  const handleExplainSelection = () => {
    setCancelled(false);
    send("explainSelection");
  };

  const renderHealthBar = () => {
    if (state.health.state === "ready" || state.health.state === "checking") {
      return null;
    }
    return (
      <section className="status-bar" aria-label="Connection status" role="alert">
        <div className="status-row">
          <span className="status-label">
            {state.health.state === "disconnected"
              ? "Can't connect to Exply"
              : state.health.message}
          </span>
          <button
            type="button"
            className="link-btn"
            onClick={handleRetryHealth}
          >
            Retry
          </button>
        </div>
      </section>
    );
  };

  const renderLearnMessage = (item: LearnMessageItem, msgIdx: number) => {
    if (item.skipTypewriter) {
      typedMessageIds.add(item.id);
      typedMessageIds.add(`${item.id}-summary`);
      typedMessageIds.add(`${item.id}-check`);
      typedMessageIds.add(`${item.id}-meaning`);
      if (item.explanation?.notes) {
        item.explanation.notes.forEach((_, noteIdx) => {
          typedMessageIds.add(`${item.id}-step-${noteIdx}`);
        });
      }
    }
    if (item.role === "user") {
      const isExplainCard =
        msgIdx === 0 && Boolean(state.learn.codeContext);
      return (
        <article key={item.id} className="msg msg-user">
          <div className="msg-user-head">
            <p className="msg-label">You</p>
            {isExplainCard && (
              <button
                type="button"
                className="msg-eye-btn"
                onClick={() => send("toggleAnnotations")}
                aria-label={
                  state.learn.annotationsVisible
                    ? "Hide highlight"
                    : "Show highlight"
                }
                title={
                  state.learn.annotationsVisible
                    ? "Hide highlight"
                    : "Show highlight"
                }
              >
                <EyeIcon visible={state.learn.annotationsVisible} />
              </button>
            )}
          </div>
          <p className="body-text">{item.text}</p>
        </article>
      );
    }

    if (item.kind === "explanation" && item.explanation) {
      const exp = item.explanation;
      const total = exp.notes.length;
      const idx = Math.max(0, Math.min(total - 1, state.learn.activeStepIndex));
      const activeNote = exp.notes[idx];
      const isLast = idx === total - 1;
      const lineLabel =
        activeNote.start_line === activeNote.end_line
          ? `Line ${activeNote.start_line}`
          : `Lines ${activeNote.start_line}-${activeNote.end_line}`;

      const summaryId = `${item.id}-summary`;
      const stepId = `${item.id}-step-${idx}`;
      const checkId = `${item.id}-check`;
      const summaryDone = revealedIds.has(summaryId) || typedMessageIds.has(summaryId);
      const stepDone = revealedIds.has(stepId) || typedMessageIds.has(stepId);
      const checkDone = revealedIds.has(checkId) || typedMessageIds.has(checkId);

      return (
        <article key={item.id} className="walkthrough">
          <GrowingBox className="summary-block">
            <span className="eyebrow">Summary</span>
            <TypewriterText
              id={summaryId}
              text={exp.summary}
              className="summary-text"
              onDone={() => markRevealed(summaryId)}
            />
          </GrowingBox>
          {summaryDone && (
            <GrowingBox className="step-card">
              <div className="step-header">
                <div className="step-meta">
                  <span className="step-counter">
                    Step {idx + 1} <span className="step-total">of {total}</span>
                  </span>
                  <span className="line-badge">{lineLabel}</span>
                </div>
                <div
                  className="step-progress"
                  role="progressbar"
                  aria-valuenow={idx + 1}
                  aria-valuemin={1}
                  aria-valuemax={total}
                  aria-label={`Step ${idx + 1} of ${total}`}
                >
                  <div
                    className="step-progress-fill"
                    style={{ width: `${((idx + 1) / total) * 100}%` }}
                  />
                </div>
              </div>
              <TypewriterText
                id={stepId}
                text={activeNote.what}
                className="step-what"
                onDone={() => markRevealed(stepId)}
              />
              <div className={`tw-fade${stepDone ? " is-visible" : ""}`}>
                <div className="disclosure">
                  <button
                    type="button"
                    className="disclosure-trigger"
                    aria-expanded={whyExpanded}
                    onClick={() => setWhyExpanded((prev) => !prev)}
                  >
                    <span>Why?</span>
                    <span className="disclosure-symbol" aria-hidden="true">
                      {whyExpanded ? "-" : "+"}
                    </span>
                  </button>
                  {whyExpanded && (
                    <div className="disclosure-body">
                      <p className="step-why">{activeNote.why}</p>
                    </div>
                  )}
                </div>
                <div className="step-nav">
                  <button
                    type="button"
                    className="secondary-btn"
                    disabled={idx === 0}
                    onClick={() => send("setWalkthroughStep", { stepIndex: idx - 1 })}
                  >
                    Prev
                  </button>
                  <button
                    type="button"
                    className="step-next-btn"
                    disabled={isLast}
                    onClick={() => send("setWalkthroughStep", { stepIndex: idx + 1 })}
                  >
                    Next
                  </button>
                </div>
              </div>
            </GrowingBox>
          )}
          {summaryDone && stepDone && isLast && (
            <GrowingBox className="checkpoint-card">
              <div className="checkpoint-head">
                <span className="eyebrow">Checkpoint</span>
                <span className="checkpoint-sub">Check yourself</span>
              </div>
              <TypewriterText
                id={checkId}
                text={exp.check_question}
                className="checkpoint-question"
                onDone={() => markRevealed(checkId)}
              />
              <div className={`tw-fade${checkDone ? " is-visible" : ""}`}>
                <button
                  type="button"
                  className="checkpoint-action"
                  onClick={() => {
                    setAnsweringCheck(true);
                    inputRef.current?.focus();
                  }}
                >
                  Answer below
                </button>
              </div>
            </GrowingBox>
          )}
        </article>
      );
    }

    if (item.kind === "debug" && item.diagnosis) {
      const d = item.diagnosis;
      const isLatest =
        state.learn.messages[state.learn.messages.length - 1]?.id === item.id;
      const meaningId = `${item.id}-meaning`;
      const showDetails = revealedIds.has(meaningId) || typedMessageIds.has(meaningId);
      return (
        <article key={item.id} className="debug-card">
          <div className="step-meta">
            <span className="eyebrow">{item.sourceLabel ?? "Runtime error"}</span>
            {d.line && <span className="line-badge">Line {d.line}</span>}
          </div>
          <TypewriterText
            id={meaningId}
            text={d.meaning}
            className="step-what"
            onDone={() => markRevealed(meaningId)}
          />
          <div className={`reveal-panel${showDetails ? " is-visible" : ""}`} aria-hidden={!showDetails}>
              <p className="step-why">
                <strong>Likely cause ({d.certainty}):</strong> {d.likely_cause}
              </p>
              <p className="body-text">
                <strong>Question:</strong> {d.question}
              </p>
              {isLatest && (
                <button
                  type="button"
                  className="checkpoint-action"
                  onClick={() => {
                    setAnsweringCheck(true);
                    inputRef.current?.focus();
                  }}
                >
                  Answer below
                </button>
              )}
              {!isLatest || expandedPreventionIds.has(item.id) ? (
                <div className="disclosure">
                  {isLatest && (
                    <button
                      type="button"
                      className="disclosure-trigger"
                      aria-expanded={true}
                      onClick={() =>
                        setExpandedPreventionIds((prev) => {
                          const next = new Set(prev);
                          next.delete(item.id);
                          return next;
                        })
                      }
                    >
                      <span>Prevention tip</span>
                      <span className="disclosure-symbol" aria-hidden="true">
                        -
                      </span>
                    </button>
                  )}
                  <div className={isLatest ? "disclosure-body" : undefined}>
                    <p className="meta-text">
                      <strong>Prevention:</strong> {d.prevention}
                    </p>
                  </div>
                </div>
              ) : (
                <div className="disclosure">
                  <button
                    type="button"
                    className="disclosure-trigger"
                    aria-expanded={false}
                    onClick={() =>
                      setExpandedPreventionIds((prev) => {
                        const next = new Set(prev);
                        next.add(item.id);
                        return next;
                      })
                    }
                  >
                    <span>Prevention tip</span>
                    <span className="disclosure-symbol" aria-hidden="true">
                      +
                    </span>
                  </button>
                </div>
              )}
          </div>
        </article>
      );
    }

    if (item.kind === "mentor") {
      const isLatest =
        state.learn.messages[state.learn.messages.length - 1]?.id === item.id;
      const showHintUnderBubble =
        isLatest &&
        item.move === "question" &&
        state.learn.sessionId &&
        state.learn.hints.length === 0 &&
        !state.learn.loading;

      return (
        <div key={item.id} className="msg-group-assistant">
          <article className="msg msg-assistant">
            <p className="msg-label">
              Exply{item.move ? ` (${item.move})` : ""}
            </p>
            <TypewriterText
              id={`${item.id}-mentor`}
              text={item.text ?? ""}
              className="body-text msg-pre"
            />
          </article>
          {showHintUnderBubble && (
            <button
              type="button"
              className="hint-link hint-link-attached"
              onClick={() => send("requestHint", { confirmFull: false })}
            >
              Need a hint?
            </button>
          )}
        </div>
      );
    }

    return (
      <article key={item.id} className="msg msg-assistant">
        <p className="msg-label">
          Exply{item.move ? ` (${item.move})` : ""}
        </p>
        <p className="body-text msg-pre">{item.text}</p>
      </article>
    );
  };

  if (!hydrated) {
    return (
      <main className="app app-loading" aria-busy="true" aria-label="Loading Exply">
        <ExplyLogo className="app-loading-logo" />
      </main>
    );
  }

  if (!state.consentAccepted) {
    return (
      <main className="app">
        {state.health.state !== "ready" && state.health.state !== "checking" && renderHealthBar()}
        <section className="consent-page" aria-label="Get started">
          <div className="consent-hero">
            <ExplyLogo className="consent-logo" />
            <h1 className="consent-title">Exply</h1>
            <p className="consent-tagline">Think. Understand. Solve.</p>
          </div>

          <ol className="consent-features" aria-label="What you can do">
            <li className="consent-feature-row">
              <span className="empty-step-num" aria-hidden="true">01</span>
              <div className="empty-step-copy">
                <span className="empty-step-title">Learn step by step</span>
                <span className="empty-step-sub">
                  Select Python code for interactive explanations.
                </span>
              </div>
            </li>
            <li className="consent-feature-row">
              <span className="empty-step-num" aria-hidden="true">02</span>
              <div className="empty-step-copy">
                <span className="empty-step-title">Debug with guidance</span>
                <span className="empty-step-sub">
                  Inspect editor issues and runtime tracebacks.
                </span>
              </div>
            </li>
            <li className="consent-feature-row">
              <span className="empty-step-num" aria-hidden="true">03</span>
              <div className="empty-step-copy">
                <span className="empty-step-title">Practice smarter</span>
                <span className="empty-step-sub">
                  Build mastery with targeted exercises and progress tracking.
                </span>
              </div>
            </li>
          </ol>

          <div className="consent-note">
            <p className="consent-note-title">
              Your code stays under your control.
            </p>
            <p className="consent-note-body">
              Only the code you explicitly select is sent to Google Gemini for
              analysis. Exply does not execute your code. Avoid selecting
              passwords, API keys, personal information, or confidential code.
            </p>
          </div>

          <div className="consent-footer">
            <label className="consent-checkbox-row">
              <input
                type="checkbox"
                className="consent-checkbox"
                checked={agreeChecked}
                onChange={(e) => setAgreeChecked(e.target.checked)}
              />
              <span className="consent-checkbox-text">
                I am 18 or older and agree to the{" "}
                <button
                  type="button"
                  className="inline-link-btn"
                  onClick={() => send("openDoc", { doc: "terms" })}
                >
                  Terms of Use
                </button>{" "}
                and{" "}
                <button
                  type="button"
                  className="inline-link-btn"
                  onClick={() => send("openDoc", { doc: "privacy" })}
                >
                  Privacy Policy
                </button>
                .
              </span>
            </label>

            <button
              type="button"
              className="practice-submit-btn consent-continue-btn"
              disabled={!agreeChecked}
              onClick={() => send("acceptConsent")}
            >
              Agree and continue
            </button>
          </div>
        </section>
      </main>
    );
  }

  if (state.auth.recoveryPending) {
    const displayError = localAuthError || state.errorMessage;
    return (
      <main className="app">
        {state.health.state !== "ready" &&
          state.health.state !== "checking" &&
          renderHealthBar()}
        <section className="auth-page" aria-label="Set new password">
          <div className="auth-hero">
            <ExplyLogo className="auth-logo" />
            <h1 className="auth-title">Set new password</h1>
            <p className="auth-subtitle">
              Choose a new password for your account.
            </p>
          </div>

          <div className="auth-card">
            <form onSubmit={handleRecoverySubmit} className="auth-form-inner" noValidate>
              <div className="auth-field">
                <label className="auth-label" htmlFor="recovery-new-password">
                  New password
                </label>
                <div className="auth-password-wrap">
                  <input
                    id="recovery-new-password"
                    className="auth-input auth-password-input"
                    type={showNewPassword ? "text" : "password"}
                    required
                    minLength={6}
                    autoComplete="new-password"
                    placeholder="At least 6 characters"
                    value={newPassword}
                    onChange={(e) => setNewPassword(e.target.value)}
                  />
                  <button
                    type="button"
                    className="auth-eye-btn"
                    aria-label={showNewPassword ? "Hide password" : "Show password"}
                    title={showNewPassword ? "Hide password" : "Show password"}
                    onClick={() => setShowNewPassword((prev) => !prev)}
                  >
                    <EyeIcon visible={showNewPassword} />
                  </button>
                </div>
              </div>

              <div className="auth-field">
                <label className="auth-label" htmlFor="recovery-confirm-password">
                  Confirm new password
                </label>
                <div className="auth-password-wrap">
                  <input
                    id="recovery-confirm-password"
                    className="auth-input auth-password-input"
                    type={showConfirmNewPassword ? "text" : "password"}
                    required
                    minLength={6}
                    autoComplete="new-password"
                    placeholder="Re-enter your new password"
                    value={confirmNewPassword}
                    onChange={(e) => setConfirmNewPassword(e.target.value)}
                  />
                  <button
                    type="button"
                    className="auth-eye-btn"
                    aria-label={
                      showConfirmNewPassword
                        ? "Hide confirm password"
                        : "Show confirm password"
                    }
                    title={
                      showConfirmNewPassword
                        ? "Hide confirm password"
                        : "Show confirm password"
                    }
                    onClick={() => setShowConfirmNewPassword((prev) => !prev)}
                  >
                    <EyeIcon visible={showConfirmNewPassword} />
                  </button>
                </div>
              </div>

              {state.authNotice && !displayError && (
                <p className="auth-notice" role="status">
                  {state.authNotice}
                </p>
              )}

              {displayError && (
                <p className="error-text auth-error" role="alert">
                  {displayError}
                </p>
              )}

              <button
                type="submit"
                className="practice-submit-btn auth-submit-btn"
                disabled={state.busy}
              >
                {state.busy ? "Updating..." : "Update password"}
              </button>
            </form>
          </div>

          <button
            type="button"
            className="auth-toggle-btn"
            onClick={() => {
              setLocalAuthError(null);
              setAuthMode("signin");
              send("cancelRecovery");
            }}
          >
            Back to sign in
          </button>
        </section>
      </main>
    );
  }

  if (!state.auth.signedIn) {
    const switchAuthMode = (next: "signin" | "signup" | "forgot") => {
      setAuthMode(next);
      setLocalAuthError(null);
      setConfirmPassword("");
      setForgotSubmitted(false);
    };
    const displayError = localAuthError || state.errorMessage;

    return (
      <main className="app">
        {state.health.state !== "ready" &&
          state.health.state !== "checking" &&
          renderHealthBar()}
        <section
          className="auth-page"
          aria-label={
            authMode === "signup"
              ? "Create account"
              : authMode === "forgot"
                ? "Reset password"
                : "Sign in"
          }
        >
          <div className="auth-hero">
            <ExplyLogo className="auth-logo" />
            <h1 className="auth-title">
              {authMode === "signup"
                ? "Create account"
                : authMode === "forgot"
                  ? "Reset password"
                  : "Sign in"}
            </h1>
            <p className="auth-subtitle">
              {authMode === "signup"
                ? "Start learning Python step by step."
                : authMode === "forgot"
                  ? "Enter your registered email address to reset your password."
                  : "Sign in to learn, debug, and practice Python."}
            </p>
          </div>

          {!state.auth.configured && (
            <div className="notice-box" role="status">
              <p className="body-text">
                Finish Exply setup in VS Code Settings before signing in.
              </p>
              <button
                type="button"
                className="link-btn"
                onClick={() => send("openSettings")}
              >
                Open Exply settings
              </button>
            </div>
          )}

          <div className="auth-card">
            {authMode !== "forgot" && (
              <>
                <button
                  type="button"
                  className="auth-google-btn"
                  disabled={state.busy || !state.auth.configured}
                  onClick={() => {
                    setLocalAuthError(null);
                    send("signInWithGoogle");
                  }}
                >
                  <svg width="15" height="15" viewBox="0 0 24 24" aria-hidden="true">
                    <path
                      fill="#EA4335"
                      d="M12 10.2v3.9h5.5c-.2 1.3-1.5 3.9-5.5 3.9-3.3 0-6-2.7-6-6s2.7-6 6-6c1.9 0 3.1.8 3.9 1.5l2.6-2.5C16.8 3.4 14.6 2.5 12 2.5 6.8 2.5 2.5 6.8 2.5 12s4.3 9.5 9.5 9.5c5.5 0 9.1-3.9 9.1-9.3 0-.6-.1-1.1-.2-1.6H12z"
                    />
                  </svg>
                  <span>Continue with Google</span>
                </button>
                <div className="auth-divider" aria-hidden="true">
                  <span>or</span>
                </div>
              </>
            )}

            <form onSubmit={handleAuthSubmit} className="auth-form-inner">
              <div className="auth-field">
                <label className="auth-label" htmlFor="auth-email">
                  Email
                </label>
                <input
                  id="auth-email"
                  className="auth-input"
                  type="email"
                  required
                  autoComplete="email"
                  placeholder="you@example.com"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                />
              </div>

              {authMode !== "forgot" && (
                <div className="auth-field">
                  <div className="auth-label-row">
                    <label className="auth-label" htmlFor="auth-password">
                      Password
                    </label>
                    {authMode === "signin" && (
                      <button
                        type="button"
                        className="auth-forgot-link"
                        onClick={() => switchAuthMode("forgot")}
                      >
                        Forgot password?
                      </button>
                    )}
                  </div>
                  <div className="auth-password-wrap">
                    <input
                      id="auth-password"
                      className="auth-input auth-password-input"
                      type={showPassword ? "text" : "password"}
                      required
                      minLength={6}
                      autoComplete={
                        authMode === "signup" ? "new-password" : "current-password"
                      }
                      placeholder={
                        authMode === "signup"
                          ? "At least 6 characters"
                          : "Enter your password"
                      }
                      value={password}
                      onChange={(e) => setPassword(e.target.value)}
                    />
                    <button
                      type="button"
                      className="auth-eye-btn"
                      aria-label={showPassword ? "Hide password" : "Show password"}
                      title={showPassword ? "Hide password" : "Show password"}
                      onClick={() => setShowPassword((prev) => !prev)}
                    >
                      <EyeIcon visible={showPassword} />
                    </button>
                  </div>
                </div>
              )}

              {authMode === "signup" && (
                <div className="auth-field">
                  <label className="auth-label" htmlFor="auth-confirm-password">
                    Confirm password
                  </label>
                  <div className="auth-password-wrap">
                    <input
                      id="auth-confirm-password"
                      className="auth-input auth-password-input"
                      type={showConfirmPassword ? "text" : "password"}
                      required
                      minLength={6}
                      autoComplete="new-password"
                      placeholder="Re-enter your password"
                      value={confirmPassword}
                      onChange={(e) => setConfirmPassword(e.target.value)}
                    />
                    <button
                      type="button"
                      className="auth-eye-btn"
                      aria-label={
                        showConfirmPassword
                          ? "Hide confirm password"
                          : "Show confirm password"
                      }
                      title={
                        showConfirmPassword
                          ? "Hide confirm password"
                          : "Show confirm password"
                      }
                      onClick={() => setShowConfirmPassword((prev) => !prev)}
                    >
                      <EyeIcon visible={showConfirmPassword} />
                    </button>
                  </div>
                </div>
              )}

              {authMode !== "forgot" && state.authNotice && !displayError && (
                <p className="auth-notice" role="status">
                  {state.authNotice}
                </p>
              )}

              {authMode !== "forgot" && displayError && (
                <p className="error-text auth-error" role="alert">
                  {displayError}
                </p>
              )}

              <button
                type="submit"
                className="practice-submit-btn auth-submit-btn"
                disabled={state.busy || !state.auth.configured}
              >
                {state.busy
                  ? authMode === "forgot"
                    ? "Sending..."
                    : "Working..."
                  : authMode === "signup"
                    ? "Create account"
                    : authMode === "forgot"
                      ? "Send reset link"
                      : "Sign in"}
              </button>

              {authMode === "forgot" && forgotSubmitted && !state.busy && (
                displayError ? (
                  <p className="error-text auth-error" role="alert">
                    {displayError}
                  </p>
                ) : (
                  state.authNotice && (
                    <p className="auth-notice" role="status">
                      {state.authNotice}
                    </p>
                  )
                )
              )}
            </form>
          </div>

          <button
            type="button"
            className="auth-toggle-btn"
            onClick={() =>
              switchAuthMode(authMode === "signin" ? "signup" : "signin")
            }
          >
            {authMode === "forgot"
              ? "Back to sign in"
              : authMode === "signup"
                ? "Already have an account? Sign in"
                : "Don't have an account? Create account"}
          </button>

          <p className="auth-legal-footer">
            <button
              type="button"
              className="inline-link-btn"
              onClick={() => send("openDoc", { doc: "terms" })}
            >
              Terms of Use
            </button>
            <span aria-hidden="true"> {"\u00b7"} </span>
            <button
              type="button"
              className="inline-link-btn"
              onClick={() => send("openDoc", { doc: "privacy" })}
            >
              Privacy Policy
            </button>
          </p>
        </section>
      </main>
    );
  }

  const tabs: { id: TabId; label: string }[] = [
    { id: "learn", label: "Learn" },
    { id: "practice", label: "Practice" },
    { id: "progress", label: "Progress" },
  ];

  const hasConversation =
    state.learn.messages.length > 0 || state.learn.codeContext !== null;
  const lastMessage = state.learn.messages[state.learn.messages.length - 1];
  const autoWaitingForAnswer =
    lastMessage?.role === "assistant" &&
    (lastMessage.kind === "debug" ||
      (lastMessage.kind === "mentor" && lastMessage.move === "question"));
  const isWaitingForAnswer = answeringCheck || autoWaitingForAnswer;
  const composerPlaceholder = isWaitingForAnswer
    ? "Write your answer..."
    : "Ask a question about the explanation...";

  if (state.profilePage.open) {
    return (
      <main className="app">
        {renderHealthBar()}
        <ProfileView
          auth={state.auth}
          profile={state.profilePage}
          send={send}
        />
      </main>
    );
  }

  return (
    <main className="app">
      {renderHealthBar()}
      <nav className="tab-bar" role="tablist" aria-label="Main sections">
        {tabs.map((tab) => (
          <button
            key={tab.id}
            type="button"
            role="tab"
            aria-selected={state.activeTab === tab.id}
            className={`tab-btn${state.activeTab === tab.id ? " active" : ""}`}
            onClick={() => send("setTab", { tab: tab.id })}
          >
            {tab.label}
          </button>
        ))}
      </nav>

      {state.historyMenuOpen && (
        <>
          <div
            className="history-backdrop"
            aria-hidden="true"
            onClick={() => send("closeHistoryMenu")}
          />
          <div
            className="history-popover"
            role="menu"
            aria-label="Recent chats"
          >
            <div className="history-popover-head">
              <span className="history-popover-title">Recent chats</span>
            </div>
            {state.historyLoading ? (
              <p className="history-popover-empty">Loading chats...</p>
            ) : state.historyError ? (
              <p className="history-popover-empty error-text">
                {state.historyError}
              </p>
            ) : state.historySessions.length === 0 ? (
              <p className="history-popover-empty">No recent chats yet.</p>
            ) : (
              <div className="history-popover-list">
                {state.historySessions.slice(0, 5).map((s) => (
                  <button
                    key={s.id}
                    type="button"
                    role="menuitem"
                    className="history-popover-item"
                    onClick={() => send("restoreSession", { sessionId: s.id })}
                  >
                    <svg
                      width="13"
                      height="13"
                      viewBox="0 0 16 16"
                      fill="none"
                      aria-hidden="true"
                      className="history-popover-icon"
                    >
                      <path
                        d="M3 3.75A1.75 1.75 0 0 1 4.75 2h6.5A1.75 1.75 0 0 1 13 3.75v5.5A1.75 1.75 0 0 1 11.25 11H6.5L3.5 13.5V11A1.75 1.75 0 0 1 3 9.25v-5.5Z"
                        stroke="currentColor"
                        strokeWidth="1.25"
                        strokeLinejoin="round"
                      />
                    </svg>
                    <span className="history-popover-copy">
                      <span className="history-popover-label">{s.title}</span>
                      <span className="history-popover-meta">{s.kind}</span>
                    </span>
                  </button>
                ))}
              </div>
            )}
            <div className="history-popover-footer">
              <button
                type="button"
                role="menuitem"
                className="history-popover-item history-popover-all"
                onClick={() => send("openAllHistory")}
              >
                <span>View all history</span>
                <span aria-hidden="true">{"\u203a"}</span>
              </button>
            </div>
          </div>
        </>
      )}

      {state.activeTab === "learn" && (
        <section className="learn-panel" role="tabpanel">
          <div
            ref={learnScrollRef}
            className="learn-content"
            onScroll={updateScrollDownVisibility}
          >
            {!hasConversation && !state.learn.loading && !state.learn.debugMode && (
              <div className="empty-state">
                <div className="empty-hero">
                  <ExplyLogo className="empty-logo" />
                  <h2 className="empty-heading">
                    Understand your code, one step at a time.
                  </h2>
                  <p className="empty-desc">
                    Select a Python snippet in your editor and explore how it
                    works.
                  </p>
                </div>
                <ol className="empty-steps-card" aria-label="How it works">
                  <li className="empty-step">
                    <span className="empty-step-num" aria-hidden="true">01</span>
                    <div className="empty-step-copy">
                      <span className="empty-step-title">Select code</span>
                      <span className="empty-step-sub">
                        Highlight a Python function or snippet.
                      </span>
                    </div>
                  </li>
                  <li className="empty-step">
                    <span className="empty-step-num" aria-hidden="true">02</span>
                    <div className="empty-step-copy">
                      <span className="empty-step-title">Get an explanation</span>
                      <span className="empty-step-sub">
                        Understand what each line does and why.
                      </span>
                    </div>
                  </li>
                  <li className="empty-step">
                    <span className="empty-step-num" aria-hidden="true">03</span>
                    <div className="empty-step-copy">
                      <span className="empty-step-title">Test your understanding</span>
                      <span className="empty-step-sub">
                        Follow the walkthrough and answer a question.
                      </span>
                    </div>
                  </li>
                </ol>
                <div className="empty-action">
                  <button
                    type="button"
                    className="primary-btn empty-cta"
                    disabled={!state.hasPythonSelection}
                    onClick={handleExplainSelection}
                  >
                    Explain selection
                  </button>
                  <button
                    type="button"
                    className="secondary-btn empty-cta"
                    onClick={() => send("openDebug")}
                  >
                    Debug an error
                  </button>
                </div>
              </div>
            )}



            {state.learn.debugMode && (
              <div className="debug-view" role="region" aria-label="Debug an error">
                <header className="debug-header">
                  <button
                    type="button"
                    className="nav-back-btn"
                    onClick={handleCloseDebug}
                  >
                    <span className="nav-chevron" aria-hidden="true">{"\u2039"}</span>
                    <span>Back</span>
                  </button>
                  <div className="debug-header-copy">
                    <h2 className="debug-title">Debug an error</h2>
                    <p className="debug-subtitle">
                      Inspect editor issues or investigate a Python error.
                    </p>
                  </div>
                </header>

                <section className="debug-section-box" aria-label="Editor diagnostics">
                  <h3 className="debug-section-title">Editor Diagnostics</h3>
                  <p className="debug-section-desc">
                    Issues reported by VS Code and installed Python extensions.
                  </p>
                  <div className="diag-list">
                    {state.learn.diagnostics.length === 0 ? (
                      <p className="meta-text">
                        No editor diagnostics found. An empty list does not mean
                        the code is error-free.
                      </p>
                    ) : (
                      state.learn.diagnostics.map((diag, idx) => (
                        <div key={idx} className="diag-item">
                          <div className="diag-item-top">
                            <span className={`diag-badge diag-badge-${diag.severity}`}>
                              Line {diag.line} ·{" "}
                              {diag.severity.charAt(0).toUpperCase() +
                                diag.severity.slice(1)}
                            </span>
                            <button
                              type="button"
                              className="diag-action-btn"
                              onClick={() =>
                                send("submitDebug", {
                                  source: "diagnostic",
                                  errorText: diag.message,
                                  line: diag.line,
                                })
                              }
                            >
                              Debug
                            </button>
                          </div>
                          <p className="diag-msg">{diag.message}</p>
                        </div>
                      ))
                    )}
                  </div>
                </section>

                <section className="debug-section-box" aria-label="Runtime error">
                  <h3 className="debug-section-title">Runtime Error</h3>
                  <p className="debug-section-desc">
                    Use this when your Python file fails while running. Copy the
                    complete terminal error output and paste it below.
                  </p>
                  <div className="debug-example-wrap">
                    <button
                      type="button"
                      className="disclosure-trigger"
                      aria-expanded={showTracebackExample}
                      onClick={() => setShowTracebackExample((prev) => !prev)}
                    >
                      <span>{showTracebackExample ? "Hide example" : "Show example"}</span>
                      <span className="disclosure-symbol" aria-hidden="true">
                        {showTracebackExample ? "-" : "+"}
                      </span>
                    </button>
                    {showTracebackExample && (
                      <pre className="code-preview debug-example">{`Traceback (most recent call last):
  File "scores.py", line 4, in <module>
    avg = total / len(scores)
ZeroDivisionError: division by zero`}</pre>
                    )}
                  </div>
                  <textarea
                    id="traceback-input"
                    aria-label="Paste the error message from your terminal here"
                    className="text-input traceback-textarea"
                    rows={4}
                    placeholder="Paste the error message from your terminal here..."
                    value={tracebackDraft}
                    onChange={(e) => setTracebackDraft(e.target.value)}
                  />
                  <button
                    type="button"
                    className="practice-submit-btn debug-submit-btn"
                    disabled={tracebackDraft.trim().length === 0 || state.learn.loading}
                    onClick={() => {
                      send("submitDebug", {
                        source: "runtime",
                        errorText: tracebackDraft.trim(),
                      });
                      setTracebackDraft("");
                    }}
                  >
                    Debug traceback
                  </button>
                </section>
              </div>
            )}



            {!state.learn.debugMode && state.learn.messages.length > 0 && (
              <div className="messages-list">
                {state.learn.messages.map((item, idx) => renderLearnMessage(item, idx))}
              </div>
            )}

            {!state.learn.debugMode &&
              state.learn.sessionId &&
              (state.learn.hints.length > 0 ||
                (autoWaitingForAnswer && lastMessage?.kind === "debug")) && (
              <div className="hints-section">
                {state.learn.hints.map((hint) => (
                  <div key={hint.level} className="hint-card">
                    <span className="eyebrow">Hint {hint.level}</span>
                    <TypewriterText
                      id={`${state.learn.sessionId ?? "s"}-hint-${hint.level}`}
                      text={hint.content}
                      className="body-text msg-pre"
                    />
                  </div>
                ))}
                {state.learn.hints.length < 5 && !state.learn.loading && (
                  confirmLevel5 ? (
                    <div className="state-card">
                      <p className="body-text">
                        The final hint reveals the complete explanation. Continue?
                      </p>
                      <div className="step-nav">
                        <button
                          type="button"
                          className="secondary-btn"
                          onClick={() => setConfirmLevel5(false)}
                        >
                          Cancel
                        </button>
                        <button
                          type="button"
                          className="step-next-btn"
                          onClick={() => {
                            setConfirmLevel5(false);
                            send("requestHint", { confirmFull: true });
                          }}
                        >
                          Show full answer
                        </button>
                      </div>
                    </div>
                  ) : (
                    <div className="hint-trigger-row">
                      <button
                        type="button"
                        className="hint-link"
                        onClick={() => {
                          if (state.learn.hints.length === 4) {
                            setConfirmLevel5(true);
                          } else {
                            send("requestHint", { confirmFull: false });
                          }
                        }}
                      >
                        {state.learn.hints.length === 0
                          ? "Need a hint?"
                          : `Another hint (${state.learn.hints.length + 1}/5)`}
                      </button>
                    </div>
                  )
                )}
              </div>
            )}

            {state.learn.loading && (
              <div className="state-card loading-card" aria-live="polite" aria-busy="true">
                <div className="status-row">
                  <span className="msg-label">
                    {slowLoading ? "Still waiting for reply..." : "Thinking..."}
                  </span>
                  <button
                    type="button"
                    className="link-btn"
                    onClick={handleCancel}
                  >
                    Cancel
                  </button>
                </div>
                <div className="skeleton-card" aria-hidden="true">
                  <div className="skeleton-line" />
                  <div className="skeleton-line short" />
                </div>
              </div>
            )}

            {!state.learn.loading && cancelled && (
              <div className="state-card" role="status">
                <div className="status-row">
                  <span className="msg-label">Request cancelled</span>
                  <button
                    type="button"
                    className="link-btn"
                    onClick={handleNewSession}
                  >
                    Clear
                  </button>
                </div>
                <p className="meta-text">
                  Your code context is kept. Ask below or run Explain selection again.
                </p>
              </div>
            )}

            {!state.learn.loading && state.learn.quotaMessage && (
              <div className="state-card" role="alert">
                <p className="msg-label">AI limit reached</p>
                <p className="body-text">{state.learn.quotaMessage}</p>
              </div>
            )}

            {!state.learn.loading && state.learn.errorMessage && (
              <div className="state-card error-card" role="alert">
                <div className="status-row">
                  <span className="msg-label error-label">Request failed</span>
                  <button
                    type="button"
                    className="link-btn"
                    onClick={() => send("retryLastRequest")}
                  >
                    Retry
                  </button>
                </div>
                <p className="error-text">{state.learn.errorMessage}</p>
              </div>
            )}
          </div>

          {!state.learn.debugMode && hasConversation && (
            <button
              type="button"
              className={`scroll-down-btn${showScrollDown ? " is-visible" : ""}`}
              tabIndex={showScrollDown ? 0 : -1}
              aria-label="Scroll to latest message"
              title="Scroll to bottom"
              onClick={scrollLearnToBottom}
            >
              <svg width="14" height="14" viewBox="0 0 16 16" fill="none" aria-hidden="true">
                <path
                  d="M8 3.25v9.5M4.25 9l3.75 3.75L11.75 9"
                  stroke="currentColor"
                  strokeWidth="1.4"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                />
              </svg>
            </button>
          )}

          {state.learn.debugMode ? null : !state.learn.sessionId ? (
            !state.learn.loading && (
              <p className="composer-empty-note" role="status">
                Select some code and click Explain selection to start learning.
              </p>
            )
          ) : (
            <form onSubmit={handleSendMessage} className="composer">
              <textarea
                ref={inputRef}
                id="mentor-input"
                aria-label={
                  isWaitingForAnswer
                    ? "Write your answer"
                    : "Ask a question about the explanation"
                }
                className="composer-input"
                rows={2}
                disabled={state.learn.loading}
                placeholder={composerPlaceholder}
                value={draft}
                onChange={(e) => setDraft(e.target.value)}
                onKeyDown={handleKeyDown}
              />
              <div className="composer-bar">
                <div className="composer-bar-left">
                  {answeringCheck && !autoWaitingForAnswer ? (
                    <button
                      type="button"
                      className="composer-secondary"
                      disabled={state.learn.loading}
                      onClick={() => setAnsweringCheck(false)}
                    >
                      Skip
                    </button>
                  ) : (
                    <button
                      type="button"
                      className="composer-secondary"
                      disabled={state.learn.loading}
                      onClick={handleJustExplain}
                    >
                      Just explain
                    </button>
                  )}
                </div>
                <button
                  type="submit"
                  className="composer-send"
                  disabled={state.learn.loading || draft.trim().length === 0}
                >
                  Send
                </button>
              </div>
            </form>
          )}
        </section>
      )}

      {state.activeTab === "practice" && (
        <PracticeView practice={state.practice} send={send} />
      )}

      {state.activeTab === "progress" && (
        <ProgressView progress={state.progress} send={send} />
      )}
    </main>
  );
}
