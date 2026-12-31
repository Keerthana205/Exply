import { type FormEvent, useEffect, useRef, useState } from "react";
import type { PracticeState, WebviewToExtensionMessage } from "../shared/messages";

const CONCEPTS: Array<{ code: string; label: string }> = [
  { code: "", label: "Any concept" },
  { code: "variables_and_types", label: "Variables and types" },
  { code: "operators_and_expressions", label: "Operators and expressions" },
  { code: "conditionals", label: "Conditionals" },
  { code: "loops", label: "Loops" },
  { code: "strings", label: "Strings" },
  { code: "lists", label: "Lists" },
  { code: "dicts_and_sets", label: "Dicts and sets" },
  { code: "functions", label: "Functions" },
  { code: "scope", label: "Scope" },
  { code: "recursion", label: "Recursion" },
  { code: "exceptions", label: "Exceptions" },
  { code: "basic_classes", label: "Basic classes" },
];

const EXERCISE_TYPES: Array<{ code: string; label: string }> = [
  { code: "", label: "Any type" },
  { code: "predict_output", label: "Predict output" },
  { code: "mcq", label: "Multiple choice" },
  { code: "find_bug", label: "Find the bug" },
  { code: "fill_blank", label: "Fill in the blank" },
  { code: "explain_code", label: "Explain code" },
  { code: "coding_problem", label: "Coding problem" },
];

function labelForConcept(code: string): string {
  return CONCEPTS.find((c) => c.code === code)?.label ?? code.replace(/_/g, " ");
}

function labelForType(code: string): string {
  return EXERCISE_TYPES.find((t) => t.code === code)?.label ?? code.replace(/_/g, " ");
}

const NO_LIBRARY_ITEMS_RE = /no exercise library|no curated exercises/i;

export function shouldShowPracticeErrorBanner(
  errorMessage: string | null
): boolean {
  return Boolean(errorMessage && errorMessage.trim().length > 0);
}

export function shouldShowSwitchToGeneratedButton(
  source: "seed" | "generated",
  errorMessage: string | null
): boolean {
  return (
    source === "seed" &&
    Boolean(errorMessage && NO_LIBRARY_ITEMS_RE.test(errorMessage))
  );
}

interface PracticeViewProps {
  practice: PracticeState;
  send: (
    type: WebviewToExtensionMessage["type"],
    payload?: Record<string, unknown>
  ) => void;
}

export function PracticeView({ practice, send }: PracticeViewProps) {
  const [conceptCode, setConceptCode] = useState(practice.selectedConcept);
  const [exerciseType, setExerciseType] = useState(practice.selectedType);
  const [source, setSource] = useState<"seed" | "generated">(practice.source);
  const [answer, setAnswer] = useState("");
  const [confirmFullHint, setConfirmFullHint] = useState(false);
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);

  const exerciseId = practice.currentExercise?.id ?? null;

  useEffect(() => {
    setAnswer("");
    setConfirmFullHint(false);
  }, [exerciseId]);

  useEffect(() => {
    const el = textareaRef.current;
    if (!el) {
      return;
    }
    el.style.height = "auto";
    el.style.height = `${Math.min(Math.max(el.scrollHeight, 52), 160)}px`;
  }, [answer, exerciseId]);

  const handleStart = (e: FormEvent) => {
    e.preventDefault();
    send("loadExercise", { conceptCode, exerciseType, source });
  };

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault();
    if (!answer.trim() || practice.loading) {
      return;
    }
    send("submitAttempt", { answer: answer.trim() });
  };

  const handleNext = () => {
    send("loadExercise", {
      conceptCode: conceptCode || practice.selectedConcept,
      exerciseType: exerciseType || practice.selectedType,
      source,
    });
  };

  if (practice.screen === "list") {
    return (
      <section className="practice-panel" role="tabpanel" aria-label="Practice">
        <div className="practice-header">
          <h2 className="practice-title">Practice Python</h2>
          <p className="practice-subtitle">
            Pick a topic and exercise format to begin.
          </p>
        </div>

        <form className="practice-setup" onSubmit={handleStart}>
          <div className="practice-source-block">
            <div className="practice-segmented" role="radiogroup" aria-label="Exercise source">
              <button
                type="button"
                role="radio"
                aria-checked={source === "generated"}
                className={`practice-segment${source === "generated" ? " is-active" : ""}`}
                onClick={() => setSource("generated")}
              >
                AI-generated
              </button>
              <button
                type="button"
                role="radio"
                aria-checked={source === "seed"}
                className={`practice-segment${source === "seed" ? " is-active" : ""}`}
                onClick={() => setSource("seed")}
              >
                Exercise library
              </button>
            </div>
            <p className="practice-source-desc">
              {source === "generated"
                ? "Fresh exercises created for your selected topic and difficulty."
                : "Predefined exercises with verified answers."}
            </p>
          </div>

          <label className="practice-format-block">
            <span className="practice-inline-label">Topic</span>
            <select
              className="practice-select"
              value={conceptCode}
              disabled={practice.loading}
              onChange={(e) => setConceptCode(e.target.value)}
            >
              {CONCEPTS.map((c) => (
                <option key={c.code || "any"} value={c.code}>
                  {c.label}
                </option>
              ))}
            </select>
          </label>

          <div className="practice-format-block">
            <span className="practice-inline-label">Format</span>
            <div className="practice-chip-grid" role="radiogroup" aria-label="Exercise type">
              {EXERCISE_TYPES.map((t) => {
                const active = exerciseType === t.code;
                return (
                  <button
                    key={t.code || "any"}
                    type="button"
                    role="radio"
                    aria-checked={active}
                    disabled={practice.loading}
                    className={`practice-chip${active ? " is-active" : ""}`}
                    onClick={() => setExerciseType(t.code)}
                  >
                    {t.label}
                  </button>
                );
              })}
            </div>
          </div>

          {shouldShowPracticeErrorBanner(practice.errorMessage) && (
            <div className="error-banner" role="alert">
              <p className="error-text">{practice.errorMessage}</p>
              {shouldShowSwitchToGeneratedButton(source, practice.errorMessage) && (
                <button
                  type="button"
                  className="practice-switch-btn"
                  onClick={() => setSource("generated")}
                >
                  Switch to AI-generated
                </button>
              )}
            </div>
          )}

          <button
            type="submit"
            className="practice-start-btn"
            disabled={practice.loading}
          >
            {practice.loading ? "Loading..." : "Start exercise"}
          </button>
        </form>
      </section>
    );
  }

  const ex = practice.currentExercise;
  if (practice.screen === "exercise" && ex) {
    const isChoice =
      (ex.type === "mcq" || ex.type === "find_bug") &&
      Array.isArray(ex.prompt.options) &&
      ex.prompt.options.length > 0;
    const isMultiLine = ex.type === "explain_code";
    const highestHint = practice.hints.reduce((m, h) => Math.max(m, h.level), 0);
    const nextHintLevel = highestHint + 1;

    return (
      <section className="practice-panel" role="tabpanel" aria-label="Practice exercise">
        <div className="practice-nav-row">
          <button
            type="button"
            className="nav-back-btn"
            onClick={() => send("resetPractice")}
          >
            <span className="nav-chevron" aria-hidden="true">{"\u2039"}</span>
            <span>Back</span>
          </button>
          <span className="practice-meta">
            {labelForConcept(ex.concept_code)} {"\u00b7"} {labelForType(ex.type)}
          </span>
        </div>

        {practice.fallback && (
          <p className="practice-fallback-note" role="status">
            Showing an exercise from the Exercise library instead.
          </p>
        )}

        <div className="practice-prompt">
          <p className="practice-question">{ex.prompt.question}</p>

          {ex.prompt.code && (
            <pre className="practice-code"><code>{ex.prompt.code}</code></pre>
          )}

          {ex.prompt.template && (
            <pre className="practice-code"><code>{ex.prompt.template}</code></pre>
          )}

          {ex.type === "coding_problem" && ex.prompt.test_script && (
            <div className="practice-coding-box">
              <pre className="practice-code"><code>{ex.prompt.test_script}</code></pre>
              <p className="practice-note">
                Run this code with your solution in the terminal, then paste
                what it prints below. Exply never runs your code.
              </p>
            </div>
          )}
        </div>

        {practice.hints.length > 0 && (
          <div className="practice-hints">
            {practice.hints.map((h) => (
              <div key={h.level} className="hint-card">
                <span className="practice-label">Hint {h.level}</span>
                <p className="hint-text">{h.content}</p>
              </div>
            ))}
          </div>
        )}

        <form className="practice-form practice-exercise-form" onSubmit={handleSubmit}>
          {isChoice ? (
            <div className="practice-options" role="radiogroup" aria-label="Answer choices">
              {ex.prompt.options!.map((opt) => (
                <label
                  key={opt.key}
                  className={`practice-option${answer === opt.key ? " is-selected" : ""}`}
                >
                  <input
                    className="practice-radio-input"
                    type="radio"
                    name="practice-choice"
                    value={opt.key}
                    checked={answer === opt.key}
                    disabled={practice.loading}
                    onChange={() => setAnswer(opt.key)}
                  />
                  <span className="practice-option-key">{opt.key.toUpperCase()}</span>
                  <span className="practice-option-text">{opt.text}</span>
                </label>
              ))}
            </div>
          ) : isMultiLine ? (
            <textarea
              ref={textareaRef}
              className="practice-textarea"
              rows={2}
              aria-label="Your explanation"
              placeholder="Explain what this code does..."
              value={answer}
              disabled={practice.loading}
              onChange={(e) => setAnswer(e.target.value)}
            />
          ) : (
            <input
              type="text"
              className="practice-input practice-code-input"
              aria-label="Your answer"
              placeholder={
                ex.type === "coding_problem"
                  ? ex.prompt.expected_line || "Paste the printed result line..."
                  : ex.type === "fill_blank"
                    ? "Enter the missing Python code..."
                    : "Enter the exact output..."
              }
              value={answer}
              disabled={practice.loading}
              onChange={(e) => setAnswer(e.target.value)}
            />
          )}

          {nextHintLevel <= 5 && (
            <div className="practice-hint-row">
              {nextHintLevel === 5 && confirmFullHint ? (
                <div className="hint-confirm-inline">
                  <span className="practice-note">Show full walkthrough?</span>
                  <button
                    type="button"
                    className="practice-hint-btn"
                    disabled={practice.loading}
                    onClick={() => {
                      setConfirmFullHint(false);
                      send("requestExerciseHint", { confirmFull: true });
                    }}
                  >
                    Yes, reveal
                  </button>
                  <button
                    type="button"
                    className="practice-hint-btn"
                    disabled={practice.loading}
                    onClick={() => setConfirmFullHint(false)}
                  >
                    Cancel
                  </button>
                </div>
              ) : (
                <button
                  type="button"
                  className="practice-hint-btn"
                  disabled={practice.loading}
                  onClick={() => {
                    if (nextHintLevel === 5) {
                      setConfirmFullHint(true);
                    } else {
                      send("requestExerciseHint", { confirmFull: false });
                    }
                  }}
                >
                  {highestHint === 0 ? "Need a hint?" : "Need another hint?"}
                </button>
              )}
            </div>
          )}

          {practice.errorMessage && (
            <div className="error-banner" role="alert">
              <p className="error-text">{practice.errorMessage}</p>
            </div>
          )}

          <button
            type="submit"
            className="practice-submit-btn"
            disabled={practice.loading || answer.trim().length === 0}
          >
            {practice.loading ? "Checking..." : "Submit"}
          </button>
        </form>
      </section>
    );
  }

  const fb = practice.feedback;
  if (practice.screen === "feedback" && fb) {
    const currentEx = practice.currentExercise;
    const isChoiceType =
      currentEx?.type === "mcq" || currentEx?.type === "find_bug";
    const expectedChoice =
      isChoiceType && fb.expected
        ? currentEx?.prompt.options?.find(
            (o) => o.key.toLowerCase() === fb.expected?.toLowerCase()
          )
        : undefined;

    return (
      <section className="practice-panel" role="tabpanel" aria-label="Exercise feedback">
        <div className="practice-nav-row">
          <button
            type="button"
            className="nav-back-btn"
            onClick={() => send("resetPractice")}
          >
            <span className="nav-chevron" aria-hidden="true">{"\u2039"}</span>
            <span>Back</span>
          </button>
          <span className="practice-meta">
            Score: {Math.round(fb.score * 100)}%
          </span>
        </div>

        <div className="practice-feedback-card">
          <div className="practice-feedback-head">
            <span className={`practice-status${fb.correct ? " is-correct" : " is-incorrect"}`}>
              {fb.correct ? "Correct" : "Not quite"}
            </span>
            {fb.selfReported && (
              <span className="practice-meta">Self-reported</span>
            )}
          </div>

          {(() => {
            const statusText = fb.correct ? "correct" : "not quite";
            const normalizedMsg = fb.message.trim().replace(/\.+$/, "").toLowerCase();
            return normalizedMsg !== statusText ? (
              <p className="practice-question">{fb.message}</p>
            ) : null;
          })()}

          {(() => {
            const rawExpl = (fb.explanation ?? "").trim();
            const isBoilerplateExpected =
              /^(expected output|expected test output|correct answer):/i.test(rawExpl);
            if (!rawExpl) {
              return null;
            }
            if (isBoilerplateExpected && fb.expected && !fb.correct) {
              return null;
            }
            return <p className="practice-explanation">{rawExpl}</p>;
          })()}

          {fb.expected && !fb.correct && (
            <div className="practice-expected">
              <span className="practice-label">Expected</span>
              {isChoiceType ? (
                <p className="practice-expected-choice">
                  {expectedChoice
                    ? `${expectedChoice.key.toUpperCase()}: ${expectedChoice.text}`
                    : fb.expected.toUpperCase()}
                </p>
              ) : (
                <pre className="practice-code"><code>{fb.expected}</code></pre>
              )}
            </div>
          )}

          {fb.checklist && fb.checklist.length > 0 && (
            <ul className="practice-checklist">
              {fb.checklist.map((item) => (
                <li key={item.item} className="practice-checklist-item">
                  <span className={item.met ? "check-met" : "check-missed"}>
                    {item.met ? "Met" : "Missing"}
                  </span>
                  <div className="practice-checklist-body">
                    <div className="check-item-title">{item.item}</div>
                    <div className="practice-note">{item.reason}</div>
                  </div>
                </li>
              ))}
            </ul>
          )}

          {fb.maxHintLevel > 0 && (
            <p className="practice-note">
              Hints used: {fb.maxHintLevel} of 5.
            </p>
          )}
        </div>

        <div className="practice-actions">
          <button
            type="button"
            className="practice-submit-btn"
            disabled={practice.loading}
            onClick={handleNext}
          >
            {practice.loading ? "Loading..." : "Next exercise"}
          </button>
          <button
            type="button"
            className="practice-secondary-btn"
            disabled={practice.loading}
            onClick={() => send("resetPractice")}
          >
            Choose another topic
          </button>
        </div>
      </section>
    );
  }

  return (
    <section className="practice-panel" role="tabpanel">
      <button
        type="button"
        className="practice-secondary-btn"
        onClick={() => send("resetPractice")}
      >
        Back to Practice
      </button>
    </section>
  );
}
