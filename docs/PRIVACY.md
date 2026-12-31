# Exply Privacy Policy

Last updated: December 30, 2026

Exply is a student portfolio MVP for learning Python inside VS Code. This page explains what data leaves your machine, where it goes, and how to delete it.

## Who can use Exply

You must be 18 years old or older to use Exply (see [TERMS.md](TERMS.md)). Do not submit confidential, proprietary, sensitive, or employer-owned code, or passwords, API keys, tokens, or other secrets.

## What data leaves your machine

| Data | Sent to Google Gemini | Stored in Supabase |
|---|---|---|
| Selected Python code or error excerpt | Yes (redacted best-effort) | Yes, with the chat |
| Chat messages and free-text answers | Yes (redacted best-effort) | Yes |
| Concept states and mistake codes | Yes, without your email or user ID | Yes |
| Email address | No | Yes, by Supabase Auth |
| Password | No | Sent to and handled by Supabase Auth (not stored by Exply) |
| Whole files, local paths, or other workspace code | No | No |

Exply only reads editor content when you trigger an explicit action. It never scans your workspace automatically.

## Google Gemini API notice

AI features send submitted code excerpts, error messages, chat messages, and free-text answers to the Google Gemini API through the Exply backend. How Google handles submitted content depends on the applicable Gemini API service tier for the configured Google Cloud project (see [ai.google.dev/gemini-api/terms](https://ai.google.dev/gemini-api/terms); regional exceptions may apply). Do not submit sensitive or personal information.

## Secret redaction

Before sending code or text to Gemini, Exply masks common patterns that look like API keys, tokens, or password assignments. This is best-effort and cannot catch every secret. Always review what you submit.

## Local storage and authentication

- Your Supabase session tokens, temporary password-recovery sessions, and single-use PKCE verifiers are stored in VS Code `SecretStorage` on your machine, never in settings files or logs.
- Backend logs record request ID, route, status code, duration, and error class (when an exception occurs). They do not record code, prompts, answers, passwords, or tokens.
- Your consent acknowledgement is held in memory for the current session (`this.sessionConsentAccepted`), not persisted to VS Code global state.

## Database security

- Supabase Row Level Security (RLS) policies are configured to limit authenticated users to reading their own rows, while `exercise_keys` is restricted to the backend service role. No system can guarantee absolute isolation or security.
- The Gemini API key and Supabase secret key stay strictly in `backend/.env` and are never shipped inside the VS Code extension.

## Deleting your data

Exply provides two separate controls:

- **Delete my learning data** (in **Progress**): deletes your rows from eight learner tables (`hints`, `attempts`, `evidence`, `concept_states`, `learner_misconceptions`, `messages`, `sessions`, and `exercises` owned by your account). It does **not** delete your `learner_profiles` row or your Supabase Auth account.
- **Delete account** (in **Profile & AI Usage**): runs the learning-data deletion above, deletes your `learner_profiles` row, and deletes your Supabase Auth user account.

Deleting data in Exply removes it from active Exply/Supabase tables as described above. Exply cannot guarantee immediate or complete deletion of copies independently retained by third-party providers (such as Google Gemini, Google OAuth, or Supabase backups and logs).

## Changes

This policy may be updated as Exply changes. Any changes will be recorded in this file and summarized in the repository history.
