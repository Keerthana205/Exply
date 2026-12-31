# Exply

Think. Understand. Solve.

Exply is a VS Code extension that helps Python beginners understand code, debug errors step by step, and practise core Python concepts.

## Features

- **Learn:** Select Python code and run **Exply: Explain Selection** for a line-by-line walkthrough synced with inline editor highlights and notes, or ask follow-up questions with **Exply: Ask About Selection** (guided mentoring before direct answers).
- **Debug & progressive hints:** Run **Exply: Debug This Error** using live editor diagnostics or pasted terminal errors. Exply skips library frames to focus on your code and reveals up to 5 sequential hints (Level 5 asks for confirmation).
- **Practice:** Six exercise types (predict output, multiple choice, find the bug, fill in the blank, coding problem, and explain code) from both AI-generated prompts and the built-in Exercise library. Exply never executes your code.
- **Progress & common mistakes:** Track concept states, recent practice history, common mistakes (with dispute control), and recommendations. Includes controls to delete learning data or delete your account.
- **Profile & AI usage:** View your skill level and rolling 24-hour AI usage limit (30 requests per user; the Exercise library remains available when the limit is reached).
- **Recent chats:** Reopen earlier Learn and Debug sessions from the sidebar title bar.

## Requirements

- VS Code 1.95 or newer.
- The **Python** extension is recommended if you want live editor diagnostics while debugging.

No local Python backend, database setup, or API key configuration is needed.

## Getting Started

1. Install the Exply extension.
2. Click the **Exply** icon in the Activity Bar.
3. Accept the first-run notice (confirming you are 18 or older and accept the Terms and Privacy Policy).
4. Create an account with email and password (and verify your email), or choose **Sign in with Google**. Forgot Password is also available from the sign-in screen.

## Data & Privacy

When you ask Exply to explain code, debug an error, mentor you, or check a free-text explanation, the selected code, error excerpt, chat message, or answer is sent to the hosted Exply backend and processed by **Google Gemini**. Exply applies best-effort secret redaction before sending text to Gemini, does not scan your whole workspace automatically, and never executes your code.

Don't submit passwords, API keys, tokens, or confidential/work code. Open **Terms & Privacy** from the Exply menu inside VS Code for full details.
