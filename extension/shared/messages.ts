export type TabId = "learn" | "practice" | "progress";

export interface HealthStatus {
  state: "checking" | "ready" | "degraded" | "disconnected";
  aiConfigured: boolean;
  dbReachable: boolean;
  message: string;
}

export interface AuthState {
  signedIn: boolean;
  email: string | null;
  configured: boolean;
  recoveryPending: boolean;
}

export interface CodeContextInfo {
  code: string;
  startLine: number;
  endLine: number;
  fileName: string;
}

export interface ExplainNote {
  start_line: number;
  end_line: number;
  what: string;
  why: string;
}

export interface ExplainData {
  summary: string;
  notes: ExplainNote[];
  flow: string[];
  concept_codes: string[];
  check_question: string;
}

export interface DiagnosticItem {
  line: number;
  severity: "error" | "warning" | "info";
  message: string;
}

export interface DebugDiagnosis {
  meaning: string;
  likely_cause: string;
  line: number | null;
  question: string;
  prevention: string;
  concept_codes: string[];
  certainty: "likely" | "possible";
}

export interface HintItem {
  level: number;
  content: string;
}

export interface LearnMessageItem {
  id: string;
  role: "user" | "assistant";
  kind: "text" | "explanation" | "mentor" | "debug";
  text?: string;
  explanation?: ExplainData;
  diagnosis?: DebugDiagnosis;
  sourceLabel?: "Editor diagnostic" | "Runtime error";
  move?: "question" | "correct" | "example" | "explain";
  concepts?: string[];
  fallback?: boolean;
  skipTypewriter?: boolean;
}

export interface LearnState {
  sessionId: string | null;
  codeContext: CodeContextInfo | null;
  messages: LearnMessageItem[];
  activeStepIndex: number;
  annotationsVisible: boolean;
  hints: HintItem[];
  debugMode: boolean;
  diagnostics: DiagnosticItem[];
  loading: boolean;
  quotaMessage: string | null;
  errorMessage: string | null;
}

export type ExerciseType =
  | "predict_output"
  | "mcq"
  | "find_bug"
  | "fill_blank"
  | "explain_code"
  | "coding_problem";

export interface ExerciseOption {
  key: string;
  text: string;
}

export interface ExerciseItem {
  id: string;
  concept_code: string;
  type: ExerciseType;
  difficulty: number;
  source: "seed" | "generated";
  prompt: {
    question: string;
    code?: string;
    template?: string;
    options?: ExerciseOption[];
    test_script?: string;
    expected_line?: string;
  };
}

export interface ChecklistFeedbackItem {
  item: string;
  met: boolean;
  reason: string;
}

export interface ExerciseFeedback {
  attemptId: string;
  correct: boolean;
  score: number;
  evaluator: string;
  maxHintLevel: number;
  duplicate: boolean;
  message: string;
  explanation?: string;
  expected?: string | null;
  misconceptionCode?: string | null;
  checklist?: ChecklistFeedbackItem[];
  selfReported?: boolean;
}

export interface PracticeState {
  screen: "list" | "exercise" | "feedback";
  selectedConcept: string;
  selectedType: string;
  source: "seed" | "generated";
  reason: string | null;
  fallback: boolean;
  currentExercise: ExerciseItem | null;
  attemptKey: string | null;
  feedback: ExerciseFeedback | null;
  hints: HintItem[];
  excludeIds: string[];
  loading: boolean;
  errorMessage: string | null;
}

export interface ProgressConcept {
  code: string;
  name: string;
  status: "not_seen" | "exposed" | "practising" | "demonstrated" | "retained";
  needs_review: boolean;
  sufficiency: "low" | "medium" | "high";
  evidence_count: number;
  demonstrated_at: string | null;
  last_evidence_at: string | null;
}

export interface ProgressMisconception {
  code: string;
  concept_code: string;
  description: string;
  status: "suspected" | "recurring" | "improving" | "resolved" | "disputed";
  occurrences: number;
  last_seen: string;
  disputed_at: string | null;
}

export interface ProgressRecommendation {
  concept_code: string;
  reason: string;
  priority_group: string;
  misconception_code: string | null;
}

export interface ProgressAttemptItem {
  id: string;
  exercise_id: string;
  correct: boolean;
  score: number;
  evaluator: string;
  max_hint_level: number;
  created_at: string;
}

export interface ProgressSessionItem {
  id: string;
  kind: string;
  title: string;
  updated_at: string;
}

export interface ProgressSummary {
  total_concepts: number;
  not_seen: number;
  exposed: number;
  practising: number;
  demonstrated: number;
  retained: number;
  needs_review: number;
  total_attempts: number;
  total_sessions: number;
}

export interface ProgressState {
  loaded: boolean;
  loading: boolean;
  errorMessage: string | null;
  section: "overview" | "mistakes" | "history";
  summary: ProgressSummary | null;
  concepts: ProgressConcept[];
  misconceptions: ProgressMisconception[];
  recommendations: ProgressRecommendation[];
  history: ProgressAttemptItem[];
  sessions: ProgressSessionItem[];
  deleteSuccess: boolean;
}

export interface ProfilePageState {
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
}

export interface AppSnapshot {
  consentAccepted: boolean;
  activeTab: TabId;
  auth: AuthState;
  health: HealthStatus;
  learn: LearnState;
  practice: PracticeState;
  progress: ProgressState;
  profilePage: ProfilePageState;
  historyMenuOpen: boolean;
  historyLoading: boolean;
  historyError: string | null;
  historySessions: ProgressSessionItem[];
  hasPythonSelection: boolean;
  errorMessage: string | null;
  authNotice: string | null;
  busy: boolean;
}

export type WebviewToExtensionMessage =
  | { type: "ready"; requestId: string; payload: Record<string, never> }
  | { type: "acceptConsent"; requestId: string; payload: Record<string, never> }
  | { type: "setTab"; requestId: string; payload: { tab: TabId } }
  | {
      type: "signIn";
      requestId: string;
      payload: { email: string; password: string };
    }
  | {
      type: "signUp";
      requestId: string;
      payload: { email: string; password: string };
    }
  | { type: "signInWithGoogle"; requestId: string; payload: Record<string, never> }
  | {
      type: "resetPassword";
      requestId: string;
      payload: { email: string };
    }
  | {
      type: "updatePassword";
      requestId: string;
      payload: { password: string; confirmPassword: string };
    }
  | { type: "cancelRecovery"; requestId: string; payload: Record<string, never> }
  | { type: "signOut"; requestId: string; payload: Record<string, never> }
  | { type: "checkHealth"; requestId: string; payload: Record<string, never> }
  | { type: "openSettings"; requestId: string; payload: Record<string, never> }
  | { type: "openDoc"; requestId: string; payload: { doc: "terms" | "privacy" } }
  | { type: "explainSelection"; requestId: string; payload: Record<string, never> }
  | {
      type: "sendMentorMessage";
      requestId: string;
      payload: { message: string; justExplain: boolean };
    }
  | { type: "newLearnSession"; requestId: string; payload: Record<string, never> }
  | { type: "clearAnnotations"; requestId: string; payload: Record<string, never> }
  | { type: "toggleAnnotations"; requestId: string; payload: Record<string, never> }
  | { type: "cancelRequest"; requestId: string; payload: Record<string, never> }
  | { type: "retryLastRequest"; requestId: string; payload: Record<string, never> }
  | { type: "setWalkthroughStep"; requestId: string; payload: { stepIndex: number } }
  | { type: "openDebug"; requestId: string; payload: Record<string, never> }
  | { type: "closeDebug"; requestId: string; payload: Record<string, never> }
  | {
      type: "submitDebug";
      requestId: string;
      payload: {
        source: "diagnostic" | "runtime";
        errorText: string;
        line?: number;
      };
    }
  | {
      type: "requestHint";
      requestId: string;
      payload: { confirmFull: boolean };
    }
  | {
      type: "loadExercise";
      requestId: string;
      payload: {
        conceptCode: string;
        exerciseType: string;
        source: "seed" | "generated";
      };
    }
  | {
      type: "submitAttempt";
      requestId: string;
      payload: { answer: string };
    }
  | {
      type: "requestExerciseHint";
      requestId: string;
      payload: { confirmFull: boolean };
    }
  | {
      type: "resetPractice";
      requestId: string;
      payload: Record<string, never>;
    }
  | {
      type: "loadProgress";
      requestId: string;
      payload: Record<string, never>;
    }
  | {
      type: "disputeMisconception";
      requestId: string;
      payload: { code: string };
    }
  | {
      type: "practiceRecommended";
      requestId: string;
      payload: { conceptCode: string };
    }
  | {
      type: "deleteMyData";
      requestId: string;
      payload: { confirm: string };
    }
  | {
      type: "restoreSession";
      requestId: string;
      payload: { sessionId: string };
    }
  | {
      type: "openRecentChats";
      requestId: string;
      payload: Record<string, never>;
    }
  | {
      type: "closeHistoryMenu";
      requestId: string;
      payload: Record<string, never>;
    }
  | {
      type: "refreshProfile";
      requestId: string;
      payload: Record<string, never>;
    }
  | {
      type: "closeProfile";
      requestId: string;
      payload: Record<string, never>;
    }
  | {
      type: "openAllHistory";
      requestId: string;
      payload: Record<string, never>;
    }
  | {
      type: "deleteAccount";
      requestId: string;
      payload: { confirm: string };
    };

export type ExtensionToWebviewMessage =
  | { type: "state"; requestId: string; payload: AppSnapshot }
  | { type: "error"; requestId: string; payload: { message: string } };

function isObject(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function isTabId(value: unknown): value is TabId {
  return value === "learn" || value === "practice" || value === "progress";
}

function isNonEmptyString(value: unknown): value is string {
  return typeof value === "string" && value.trim().length > 0;
}

export function parseWebviewMessage(
  raw: unknown
): WebviewToExtensionMessage | null {
  if (!isObject(raw)) {
    return null;
  }
  const { type, requestId, payload } = raw;
  if (typeof type !== "string" || typeof requestId !== "string" || !isObject(payload)) {
    return null;
  }

  switch (type) {
    case "ready":
      return { type: "ready", requestId, payload: {} };
    case "acceptConsent":
      return { type: "acceptConsent", requestId, payload: {} };
    case "signOut":
      return { type: "signOut", requestId, payload: {} };
    case "checkHealth":
      return { type: "checkHealth", requestId, payload: {} };
    case "openSettings":
      return { type: "openSettings", requestId, payload: {} };
    case "explainSelection":
      return { type: "explainSelection", requestId, payload: {} };
    case "newLearnSession":
      return { type: "newLearnSession", requestId, payload: {} };
    case "clearAnnotations":
      return { type: "clearAnnotations", requestId, payload: {} };
    case "toggleAnnotations":
      return { type: "toggleAnnotations", requestId, payload: {} };
    case "cancelRequest":
      return { type: "cancelRequest", requestId, payload: {} };
    case "retryLastRequest":
      return { type: "retryLastRequest", requestId, payload: {} };
    case "openDebug":
      return { type: "openDebug", requestId, payload: {} };
    case "closeDebug":
      return { type: "closeDebug", requestId, payload: {} };
    case "openDoc":
      if (payload.doc !== "terms" && payload.doc !== "privacy") {
        return null;
      }
      return { type: "openDoc", requestId, payload: { doc: payload.doc } };
    case "setTab":
      if (!isTabId(payload.tab)) {
        return null;
      }
      return { type: "setTab", requestId, payload: { tab: payload.tab } };
    case "signIn":
      if (!isNonEmptyString(payload.email) || typeof payload.password !== "string" || payload.password.length === 0) {
        return null;
      }
      return {
        type: "signIn",
        requestId,
        payload: { email: payload.email.trim(), password: payload.password },
      };
    case "signUp":
      if (!isNonEmptyString(payload.email) || typeof payload.password !== "string" || payload.password.length < 6) {
        return null;
      }
      return {
        type: "signUp",
        requestId,
        payload: { email: payload.email.trim(), password: payload.password },
      };
    case "signInWithGoogle":
      return { type: "signInWithGoogle", requestId, payload: {} };
    case "resetPassword":
      if (!isNonEmptyString(payload.email)) {
        return null;
      }
      return {
        type: "resetPassword",
        requestId,
        payload: { email: payload.email.trim() },
      };
    case "updatePassword":
      if (
        typeof payload.password !== "string" ||
        typeof payload.confirmPassword !== "string"
      ) {
        return null;
      }
      return {
        type: "updatePassword",
        requestId,
        payload: {
          password: payload.password,
          confirmPassword: payload.confirmPassword,
        },
      };
    case "cancelRecovery":
      return { type: "cancelRecovery", requestId, payload: {} };
    case "sendMentorMessage":
      if (!isNonEmptyString(payload.message) || typeof payload.justExplain !== "boolean") {
        return null;
      }
      return {
        type: "sendMentorMessage",
        requestId,
        payload: {
          message: payload.message.trim(),
          justExplain: payload.justExplain,
        },
      };
    case "setWalkthroughStep":
      if (
        typeof payload.stepIndex !== "number" ||
        !Number.isInteger(payload.stepIndex) ||
        payload.stepIndex < 0
      ) {
        return null;
      }
      return {
        type: "setWalkthroughStep",
        requestId,
        payload: { stepIndex: payload.stepIndex },
      };
    case "submitDebug": {
      if (
        (payload.source !== "diagnostic" && payload.source !== "runtime") ||
        !isNonEmptyString(payload.errorText)
      ) {
        return null;
      }
      const line =
        typeof payload.line === "number" && Number.isInteger(payload.line) && payload.line >= 1
          ? payload.line
          : undefined;
      return {
        type: "submitDebug",
        requestId,
        payload: {
          source: payload.source,
          errorText: payload.errorText.trim(),
          line,
        },
      };
    }
    case "requestHint":
      if (typeof payload.confirmFull !== "boolean") {
        return null;
      }
      return {
        type: "requestHint",
        requestId,
        payload: { confirmFull: payload.confirmFull },
      };
    case "loadExercise": {
      const conceptCode =
        typeof payload.conceptCode === "string" ? payload.conceptCode : "";
      const exerciseType =
        typeof payload.exerciseType === "string" ? payload.exerciseType : "";
      const source = payload.source === "generated" ? "generated" : "seed";
      return {
        type: "loadExercise",
        requestId,
        payload: { conceptCode, exerciseType, source },
      };
    }
    case "submitAttempt":
      if (!isNonEmptyString(payload.answer)) {
        return null;
      }
      return {
        type: "submitAttempt",
        requestId,
        payload: { answer: payload.answer.trim() },
      };
    case "requestExerciseHint":
      if (typeof payload.confirmFull !== "boolean") {
        return null;
      }
      return {
        type: "requestExerciseHint",
        requestId,
        payload: { confirmFull: payload.confirmFull },
      };
    case "resetPractice":
      return { type: "resetPractice", requestId, payload: {} };
    case "loadProgress":
      return { type: "loadProgress", requestId, payload: {} };
    case "disputeMisconception":
      if (!isNonEmptyString(payload.code)) {
        return null;
      }
      return {
        type: "disputeMisconception",
        requestId,
        payload: { code: payload.code.trim() },
      };
    case "practiceRecommended":
      if (!isNonEmptyString(payload.conceptCode)) {
        return null;
      }
      return {
        type: "practiceRecommended",
        requestId,
        payload: { conceptCode: payload.conceptCode.trim() },
      };
    case "deleteMyData":
      if (!isNonEmptyString(payload.confirm)) {
        return null;
      }
      return {
        type: "deleteMyData",
        requestId,
        payload: { confirm: payload.confirm.trim() },
      };
    case "restoreSession":
      if (!isNonEmptyString(payload.sessionId)) {
        return null;
      }
      return {
        type: "restoreSession",
        requestId,
        payload: { sessionId: payload.sessionId.trim() },
      };
    case "openRecentChats":
      return { type: "openRecentChats", requestId, payload: {} };
    case "closeHistoryMenu":
      return { type: "closeHistoryMenu", requestId, payload: {} };
    case "refreshProfile":
      return { type: "refreshProfile", requestId, payload: {} };
    case "closeProfile":
      return { type: "closeProfile", requestId, payload: {} };
    case "openAllHistory":
      return { type: "openAllHistory", requestId, payload: {} };
    case "deleteAccount":
      if (!isNonEmptyString(payload.confirm)) {
        return null;
      }
      return {
        type: "deleteAccount",
        requestId,
        payload: { confirm: payload.confirm.trim() },
      };
    default:
      return null;
  }
}
