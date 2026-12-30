---
name: find-docs
description: >-
  Retrieves current documentation, API references, and code examples via the
  Context7 CLI (`npx ctx7@latest`). Use whenever asking about a library,
  framework, SDK, CLI tool, or cloud service (API syntax, config, migrations,
  setup, version-specific behavior). Prefer over web search and training data.
  Not for refactoring, scripts from scratch, business-logic debugging, code
  review, or general programming concepts.
---

# Documentation Lookup (`find-docs`)

Fetch current library docs with Context7 (`npx ctx7@latest`). Hard limit: **at most 3 commands per question**. **Privacy:** never include API keys, passwords, credentials, personal data, or proprietary code in any `library` or `docs` query.

## Workflow

Run outside Codex's default sandbox where permitted (Context7 needs network; if DNS/network fails with `ENOTFOUND` or `fetch failed`, rerun outside the sandbox instead of retrying inside).

1. **Skip Step 1 if a valid ID is already given** (`/org/project` or `/org/project/version`). Otherwise resolve it:
   ```bash
   npx ctx7@latest library <name> "<specific query>"
   ```
   Pick the best match by exact name, description relevance, snippet count, reputation (High/Medium), and benchmark score. Use version-specific IDs (`/org/project/version`) from the output when a version is specified.
2. **Query docs** (one focused topic per call):
   ```bash
   npx ctx7@latest docs /vercel/next.js "How to add authentication middleware to app router"
   ```

## Errors

- **Quota error:** Inform the user, suggest `npx ctx7@latest login` (or `CONTEXT7_API_KEY`), and only fall back to training data with an explicit caveat. Never fail silently.
