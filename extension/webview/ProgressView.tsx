import { useEffect, useState } from "react";
import type { ProgressState, WebviewToExtensionMessage } from "../shared/messages";

const STATUS_LABELS: Record<string, string> = {
  not_seen: "Not seen",
  exposed: "Exposed",
  practising: "Practising",
  demonstrated: "Demonstrated",
  retained: "Retained",
};

const MIS_STATUS_LABELS: Record<string, string> = {
  suspected: "Possible",
  recurring: "Recurring",
  improving: "Improving",
  resolved: "Resolved",
  disputed: "Disputed",
};

function formatDate(iso: string | null): string {
  if (!iso) {
    return "";
  }
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) {
    return "";
  }
  return d.toLocaleDateString(undefined, { month: "short", day: "numeric" });
}

interface ProgressViewProps {
  progress: ProgressState;
  send: (
    type: WebviewToExtensionMessage["type"],
    payload?: Record<string, unknown>
  ) => void;
}

export function ProgressView({ progress, send }: ProgressViewProps) {
  const [section, setSection] = useState<"overview" | "mistakes" | "history">(
    progress.section || "overview"
  );
  const [expandedConcept, setExpandedConcept] = useState<string | null>(null);

  useEffect(() => {
    if (progress.section) {
      setSection(progress.section);
    }
  }, [progress.section]);
  const [showAllAttempts, setShowAllAttempts] = useState(false);
  const [showAllSessions, setShowAllSessions] = useState(false);
  const [deleteConfirm, setDeleteConfirm] = useState("");
  const [showDelete, setShowDelete] = useState(false);

  const summary = progress.summary;
  const activeMisCount = progress.misconceptions.filter(
    (m) => m.status !== "resolved" && m.status !== "disputed"
  ).length;
  const visibleAttempts = showAllAttempts
    ? progress.history
    : progress.history.slice(0, 5);
  const visibleSessions = showAllSessions
    ? progress.sessions
    : progress.sessions.slice(0, 5);

  return (
    <section className="progress-panel" role="tabpanel" aria-label="Progress">
      <div className="progress-header">
        <div>
          <h2 className="progress-title">Progress</h2>
          <p className="progress-subtitle">
            Your Python progress and recent practice history.
          </p>
        </div>
        <button
          type="button"
          className="progress-refresh-btn"
          disabled={progress.loading}
          onClick={() => send("loadProgress")}
        >
          {progress.loading ? "Loading..." : "Refresh"}
        </button>
      </div>

      {progress.deleteSuccess && (
        <p className="progress-note" role="status">
          Your learning data has been deleted.
        </p>
      )}

      {progress.errorMessage && (
        <div className="error-banner" role="alert">
          <p className="error-text">{progress.errorMessage}</p>
        </div>
      )}

      {summary && (
        <div className="progress-summary-grid" aria-label="Summary">
          <div className="progress-stat">
            <span
              className={`progress-stat-val${summary.practising > 0 ? " is-info" : ""}`}
            >
              {summary.practising}
            </span>
            <span className="progress-stat-label">Practising</span>
          </div>
          <div className="progress-stat">
            <span
              className={`progress-stat-val${summary.demonstrated > 0 ? " is-passed" : ""}`}
            >
              {summary.demonstrated}
            </span>
            <span className="progress-stat-label">Demonstrated</span>
          </div>
          <div className="progress-stat">
            <span
              className={`progress-stat-val${summary.retained > 0 ? " is-passed" : ""}`}
            >
              {summary.retained}
            </span>
            <span className="progress-stat-label">Retained</span>
          </div>
          <div className="progress-stat">
            <span className="progress-stat-val">{summary.total_attempts}</span>
            <span className="progress-stat-label">Attempts</span>
          </div>
        </div>
      )}

      <div className="practice-segmented progress-subtabs" role="tablist" aria-label="Progress sections">
        <button
          type="button"
          role="tab"
          aria-selected={section === "overview"}
          className={`practice-segment${section === "overview" ? " is-active" : ""}`}
          onClick={() => setSection("overview")}
        >
          Overview
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={section === "mistakes"}
          className={`practice-segment${section === "mistakes" ? " is-active" : ""}`}
          onClick={() => setSection("mistakes")}
        >
          {activeMisCount > 0 ? `Mistakes (${activeMisCount})` : "Mistakes"}
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={section === "history"}
          className={`practice-segment${section === "history" ? " is-active" : ""}`}
          onClick={() => setSection("history")}
        >
          History
        </button>
      </div>

      {!progress.loaded && progress.loading && (
        <p className="progress-note">Loading your learning progress...</p>
      )}

      {section === "overview" && (
        <>
          {progress.recommendations.length > 0 && (
            <div className="progress-section">
              <h3 className="progress-section-title">Recommended next</h3>
              <div className="progress-list">
                {progress.recommendations.map((rec) => (
                  <div key={rec.concept_code} className="progress-rec-row">
                    <div className="progress-rec-copy">
                      <span className="progress-row-title">
                        {rec.concept_code.replace(/_/g, " ")}
                      </span>
                      <span className="progress-note">{rec.reason}</span>
                    </div>
                    <button
                      type="button"
                      className="diag-action-btn"
                      onClick={() =>
                        send("practiceRecommended", { conceptCode: rec.concept_code })
                      }
                    >
                      Practice
                    </button>
                  </div>
                ))}
              </div>
            </div>
          )}

          {progress.concepts.length > 0 && (
            <div className="progress-section">
              <h3 className="progress-section-title">Concepts</h3>
              <div className="progress-list">
                {progress.concepts.map((c) => {
                  const isOpen = expandedConcept === c.code;
                  return (
                    <div key={c.code} className="progress-concept-row">
                      <button
                        type="button"
                        className="progress-concept-btn"
                        aria-expanded={isOpen}
                        onClick={() => setExpandedConcept(isOpen ? null : c.code)}
                      >
                        <span className="progress-row-title">{c.name}</span>
                        <span className="progress-status-group">
                          {c.needs_review && (
                            <span className="progress-review-tag">Needs review</span>
                          )}
                          <span
                            className={`progress-state-pill progress-state-${c.status}`}
                          >
                            {STATUS_LABELS[c.status] ?? c.status}
                          </span>
                        </span>
                      </button>
                      {isOpen && (
                        <div className="progress-concept-detail">
                          <span>Activities: {c.evidence_count}</span>
                          <span>Based on practice: {c.sufficiency}</span>
                          {c.last_evidence_at && (
                            <span>Last: {formatDate(c.last_evidence_at)}</span>
                          )}
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            </div>
          )}
        </>
      )}

      {section === "mistakes" && (
        <div className="progress-section">
          <h3 className="progress-section-title">Common mistakes to review</h3>
          {progress.misconceptions.length === 0 ? (
            <p className="progress-empty-note">
              No mistakes tracked yet. Topics to review will show up here as you practice.
            </p>
          ) : (
            <div className="progress-list">
              {progress.misconceptions.map((m) => (
                <div key={m.code} className="progress-mis-row">
                  <div className="progress-rec-copy">
                    <span className="progress-mis-head">
                      <span className={`progress-mis-pill progress-mis-${m.status}`}>
                        {MIS_STATUS_LABELS[m.status] ?? m.status}
                      </span>
                      <span className="progress-state-text">{m.occurrences}x</span>
                    </span>
                    <span className="progress-note">{m.description}</span>
                  </div>
                  {m.status !== "disputed" && m.status !== "resolved" && (
                    <button
                      type="button"
                      className="diag-action-btn"
                      disabled={progress.loading}
                      onClick={() => send("disputeMisconception", { code: m.code })}
                    >
                      Dispute
                    </button>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {section === "history" && (
        <>
          <div className="progress-section">
            <h3 className="progress-section-title">Recent attempts</h3>
            {progress.history.length === 0 ? (
              <p className="progress-empty-note">No practice attempts yet.</p>
            ) : (
              <>
                <div className="progress-list">
                  {visibleAttempts.map((att) => (
                    <div key={att.id} className="progress-history-row">
                      <span className="progress-row-title">
                        <span className={att.correct ? "progress-attempt-ok" : "progress-attempt-miss"}>
                          {att.correct ? "Correct" : "Not quite"}
                        </span>
                        {" · "}
                        {Math.round(Number(att.score) * 100)}%
                      </span>
                      <span className="progress-state-text">
                        {formatDate(att.created_at)}
                      </span>
                    </div>
                  ))}
                </div>
                {progress.history.length > 5 && (
                  <button
                    type="button"
                    className="progress-more-btn"
                    onClick={() => setShowAllAttempts((v) => !v)}
                  >
                    {showAllAttempts
                      ? "Show fewer"
                      : `Show more (${progress.history.length - 5} more)`}
                  </button>
                )}
              </>
            )}
          </div>

          <div className="progress-section">
            <h3 className="progress-section-title">Recent sessions</h3>
            {progress.sessions.length === 0 ? (
              <p className="progress-empty-note">No learning sessions yet.</p>
            ) : (
              <>
                <div className="progress-list">
                  {visibleSessions.map((s) => (
                    <button
                      key={s.id}
                      type="button"
                      className="progress-session-btn"
                      disabled={progress.loading}
                      onClick={() => send("restoreSession", { sessionId: s.id })}
                    >
                      <span className="progress-row-title progress-truncate">
                        {s.title}
                      </span>
                      <span className="progress-state-text">{s.kind}</span>
                    </button>
                  ))}
                </div>
                {progress.sessions.length > 5 && (
                  <button
                    type="button"
                    className="progress-more-btn"
                    onClick={() => setShowAllSessions((v) => !v)}
                  >
                    {showAllSessions
                      ? "Show fewer"
                      : `Show more (${progress.sessions.length - 5} more)`}
                  </button>
                )}
              </>
            )}
          </div>
        </>
      )}

      <div className="progress-danger-zone">
        <button
          type="button"
          className="progress-danger-trigger"
          aria-expanded={showDelete}
          onClick={() => setShowDelete((v) => !v)}
        >
          <span>Delete my data</span>
          <span className="disclosure-symbol" aria-hidden="true">
            {showDelete ? "-" : "+"}
          </span>
        </button>
        {showDelete && (
          <div className="progress-delete-box">
            <p className="progress-note">
              Type <strong>DELETE</strong> to permanently erase your sessions,
              attempts, hints, evidence, and concept states.
            </p>
            <input
              type="text"
              className="practice-input"
              aria-label="Type DELETE to confirm"
              placeholder="DELETE"
              value={deleteConfirm}
              onChange={(e) => setDeleteConfirm(e.target.value)}
            />
            <button
              type="button"
              className="progress-delete-btn"
              disabled={deleteConfirm.trim() !== "DELETE" || progress.loading}
              onClick={() => {
                send("deleteMyData", { confirm: deleteConfirm.trim() });
                setDeleteConfirm("");
                setShowDelete(false);
              }}
            >
              Erase learning data
            </button>
          </div>
        )}
      </div>
    </section>
  );
}
