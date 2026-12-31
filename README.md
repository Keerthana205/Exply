# <img src="extension/media/exply-logo.svg" alt="Exply logo" width="32" align="absmiddle" /> Exply

Think. Understand. Solve.

Exply is a VS Code extension that helps Python beginners understand code, debug errors themselves, and practise concepts with an evidence-based learner model.

**[Download Exply v0.1.0](https://github.com/Keerthana205/Exply/releases/tag/v0.1.0)**

A portfolio project, not a commercial product.

## Screenshots

### Learn

![Exply step-by-step code explanation synced with an inline editor annotation](docs/screenshots/02-learn-explanation.png)
*Line-by-line walkthrough synced with inline editor highlights and notes.*

### Debug & Progressive Hints

![Exply guided error diagnosis with a question and hint link](docs/screenshots/04-debug-diagnosis.png)
*Guided diagnosis asks a reflection question before revealing hints.*

### Practice

![Exply active Find the bug exercise](docs/screenshots/06-practice-exercise.png)
*A Find the bug exercise from the Practice tab.*

### Progress

![Exply Progress dashboard showing attempts, recommendations, and concept states](docs/screenshots/07-progress-dashboard.png)
*Tracks concept progress, recommendations, common mistakes, and practice history.*

## What Exply Includes

- **Three sidebar tabs:** Learn, Practice, and Progress (plus Profile & AI Usage and Recent chats)
- **Code explanation & Socratic mentor (Learn):** line-by-line walkthroughs synced to the active editor step, guiding questions before direct answers, and inline annotation toggle
- **Debugging & progressive hints:** reads live editor diagnostics and pasted terminal errors, skips library frames to point to user code, and provides 5-level sequential hints (with confirmation on Level 5)
- **Practice (6 exercise types):** AI-generated and Exercise library items (48 verified seed exercises across 12 Python concepts and 30 tracked mistake types), idempotent submissions, AST checking for blanks, and self-reported test checks (Exply never executes learner code)
- **Evidence-based learner model & Progress dashboard:** concept states, activity counts, common mistakes with dispute control, session restoration, recommendations, and delete data / delete account controls
- **Authentication & safety:** email/password sign-up with email verification, Google OAuth, Forgot Password to Set New Password (PKCE), backend auth proxy, rolling 24-hour AI usage limit (30 requests/user), strict RLS policies, and secret redaction before Gemini calls

## Using Exply (Normal Users)

Exply works out of the box with zero configuration. It automatically connects to the hosted Vercel backend (`https://exply-rust.vercel.app`) and the configured Supabase project. You do **not** need to install Python, run FastAPI locally, configure Supabase settings, or supply a Gemini API key.

1. Install the Exply VS Code extension (VS Code 1.95 or newer).
2. Open the Exply icon in the Activity Bar and sign in or create an account.

## Local Developer Setup (Windows)

Developers who want to run the backend locally or contribute to Exply need:

- VS Code 1.95 or newer
- Node.js LTS (22.x verified)
- Python 3.11 or newer (3.13 verified)
- Git
- Free Supabase project
- Free Gemini API key from Google AI Studio

### 1. Supabase Database & Auth

1. Open **Supabase Dashboard -> SQL Editor -> New query** and run these migrations in order:
   - `supabase/migrations/001_initial_schema.sql`
   - `supabase/migrations/002_phase2_learning.sql`
   - `supabase/migrations/003_debug_and_hints.sql`
   - `supabase/migrations/004_exercises_and_attempts.sql`
   - `supabase/migrations/005_learner_intelligence.sql`
   - `supabase/migrations/006_evidence_exercise_fk.sql`
   - `supabase/migrations/007_ai_usage_rate_limit.sql`
2. Open **Authentication -> Sign In / Providers -> Email** and enable **Confirm email**.
3. Open **Authentication -> URL Configuration -> Redirect URLs** and add:
   - `vscode://exply-local.exply/auth-callback`
   - (Optional for VS Code Insiders: `vscode-insiders://exply-local.exply/auth-callback`)

### 2. Backend

From the repository root in PowerShell:

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item ..\.env.example .env
```

Edit `backend/.env` and set `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY`, `SUPABASE_SECRET_KEY`, and `GEMINI_API_KEY`. Never commit `backend/.env`.

Verify seeds and load them into Supabase:

```powershell
python scripts/verify_seeds.py
python scripts/seed_db.py
```

Optional live Gemini smoke check:

```powershell
python scripts/gemini_smoke.py
```

Start the backend (binds to `127.0.0.1:8000` only, no browser CORS):

```powershell
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

### 3. Extension

From the repository root:

```powershell
cd extension
npm install
npm run build
```

Open the repository root in VS Code and press `F5` to launch the Extension Development Host.

In Settings (`Ctrl+,`), search for `Exply` to override the defaults when using a local backend or a different Supabase project:

- `exply.backendUrl` -> `http://127.0.0.1:8000` (overrides the hosted Vercel default)
- `exply.supabaseUrl` -> your Supabase project URL
- `exply.supabasePublishableKey` -> your Supabase publishable key (`sb_publishable_...`)

Do not place `SUPABASE_SECRET_KEY` or `GEMINI_API_KEY` in VS Code settings.

## Packaging a `.vsix`

From `extension/` after running `npm run build`:

```powershell
npx @vscode/vsce package
```

Install in a clean VS Code profile:

```powershell
code --install-extension exply-0.1.0.vsix
```

## Running Tests

Backend:

```powershell
cd backend
.\.venv\Scripts\python.exe scripts\verify_seeds.py
.\.venv\Scripts\python.exe -m ruff check app tests scripts
.\.venv\Scripts\python.exe -m pytest -q
```

Extension:

```powershell
cd extension
npm run typecheck
npm test
npm run build
```

## Documentation

- Privacy Policy: [docs/PRIVACY.md](docs/PRIVACY.md)
- Terms of Use: [docs/TERMS.md](docs/TERMS.md)
