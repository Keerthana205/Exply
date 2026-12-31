import { useState } from "react";
import { formatWaitDuration } from "../shared/formatters";
import type {
  AuthState,
  ProfilePageState,
  WebviewToExtensionMessage,
} from "../shared/messages";

interface ProfileViewProps {
  auth: AuthState;
  profile: ProfilePageState;
  send: (
    type: WebviewToExtensionMessage["type"],
    payload?: Record<string, unknown>
  ) => void;
}

function getInitials(email: string | null): string {
  if (!email) {
    return "U";
  }
  const local = email.split("@")[0] ?? "";
  return local.slice(0, 1).toUpperCase() || "U";
}

function pct(used: number, limit: number): number {
  if (limit <= 0) {
    return 0;
  }
  return Math.max(0, Math.min(100, Math.round((used / limit) * 100)));
}

export function ProfileView({ auth, profile, send }: ProfileViewProps) {
  const [showDelete, setShowDelete] = useState(false);
  const [deleteConfirm, setDeleteConfirm] = useState("");
  const dailyPct = pct(profile.dailyUsed, profile.dailyLimit);
  const dailyAtLimit = profile.dailyUsed >= profile.dailyLimit;

  return (
    <section className="profile-panel" role="region" aria-label="Profile and AI usage">
      <div className="profile-nav-row">
        <button
          type="button"
          className="nav-back-btn"
          onClick={() => send("closeProfile")}
        >
          <span className="nav-chevron" aria-hidden="true">{"\u2039"}</span>
          <span>Back</span>
        </button>
        <button
          type="button"
          className="progress-refresh-btn"
          disabled={profile.loading}
          onClick={() => send("refreshProfile")}
        >
          {profile.loading ? "Loading..." : "Refresh"}
        </button>
      </div>

      <div className="profile-account-card">
        <div className="profile-avatar" aria-hidden="true">
          {getInitials(auth.email)}
        </div>
        <div className="profile-account-copy">
          <span className="profile-email">{auth.email ?? "Signed in"}</span>
          <span className="profile-level-row">
            <span className="profile-level-pill">
              {profile.selfLevel}
            </span>
            <span className="profile-meta">Python learner</span>
          </span>
        </div>
      </div>

      {profile.errorMessage && (
        <div className="error-banner" role="alert">
          <p className="error-text">{profile.errorMessage}</p>
        </div>
      )}

      <div className="profile-section">
        <h3 className="progress-section-title">AI Usage</h3>
        <div className="profile-usage-card">
          <div className="profile-usage-block">
            <div className="profile-usage-head">
              <span className="profile-usage-label">Last 24 hours</span>
              <span className={`profile-usage-count${dailyAtLimit ? " is-limit" : ""}`}>
                {profile.dailyUsed} / {profile.dailyLimit}
              </span>
            </div>
            <div
              className="profile-meter"
              role="progressbar"
              aria-valuenow={profile.dailyUsed}
              aria-valuemin={0}
              aria-valuemax={profile.dailyLimit}
              aria-label="AI calls in the last 24 hours"
            >
              <div
                className={`profile-meter-fill${dailyAtLimit ? " is-limit" : ""}`}
                style={{ width: `${dailyPct}%` }}
              />
            </div>
            <span className="progress-note">
              {(() => {
                const waitText = formatWaitDuration(profile.dailyResetsInSeconds);
                if (dailyAtLimit) {
                  return waitText
                    ? `You've reached your AI usage limit. Try again in ${waitText}.`
                    : "You've reached your AI usage limit.";
                }
                return "Resets gradually as requests pass the 24-hour window.";
              })()}
            </span>
          </div>
        </div>
      </div>

      <div className="profile-section">
        <h3 className="progress-section-title">Legal</h3>
        <div className="progress-list">
          <button
            type="button"
            className="progress-session-btn"
            onClick={() => send("openDoc", { doc: "terms" })}
          >
            <span className="progress-row-title">Terms of Use</span>
            <span className="progress-state-text">Open</span>
          </button>
          <button
            type="button"
            className="progress-session-btn"
            onClick={() => send("openDoc", { doc: "privacy" })}
          >
            <span className="progress-row-title">Privacy Policy</span>
            <span className="progress-state-text">Open</span>
          </button>
        </div>
      </div>

      <div className="profile-footer">
        <button
          type="button"
          className="profile-signout-btn"
          disabled={profile.loading}
          onClick={() => send("signOut")}
        >
          <svg width="14" height="14" viewBox="0 0 16 16" fill="none" aria-hidden="true">
            <path
              d="M6.5 2.5H3.75A1.25 1.25 0 0 0 2.5 3.75v8.5a1.25 1.25 0 0 0 1.25 1.25H6.5M10.5 11l3-3-3-3M13.5 8H6"
              stroke="currentColor"
              strokeWidth="1.35"
              strokeLinecap="round"
              strokeLinejoin="round"
            />
          </svg>
          <span>Sign out</span>
        </button>

        <div className="profile-delete-wrap">
          <button
            type="button"
            className="progress-danger-trigger"
            aria-expanded={showDelete}
            onClick={() => setShowDelete((v) => !v)}
          >
            <span>Delete account</span>
            <span className="disclosure-symbol" aria-hidden="true">
              {showDelete ? "-" : "+"}
            </span>
          </button>
          {showDelete && (
            <div className="progress-delete-box">
              <p className="progress-note">
                Type <strong>DELETE</strong> to permanently delete your account
                and all learning data.
              </p>
              <input
                type="text"
                className="practice-input"
                aria-label="Type DELETE to confirm account deletion"
                placeholder="DELETE"
                value={deleteConfirm}
                onChange={(e) => setDeleteConfirm(e.target.value)}
              />
              <button
                type="button"
                className="progress-delete-btn"
                disabled={deleteConfirm.trim() !== "DELETE" || profile.loading}
                onClick={() => {
                  send("deleteAccount", { confirm: deleteConfirm.trim() });
                  setDeleteConfirm("");
                  setShowDelete(false);
                }}
              >
                {profile.loading ? "Deleting..." : "Permanently delete account"}
              </button>
            </div>
          )}
        </div>
      </div>
    </section>
  );
}
