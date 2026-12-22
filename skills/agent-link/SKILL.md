---
name: agent-link
description: "Message channel between coding-agent CLIs (Antigravity/agy, Codex, Claude, Gemini...) running in Herdr panes. Use when the user asks to hand off, send, or ask another agent something (e.g. 'send this plan to codex for review', 'ask agy to check X', 'spawn a codex pane to review'), to spawn a helper agent in a split pane, or when a request arrives prefixed with [agent-link]. Requires HERDR_ENV=1."
---

# agent-link

A file-backed channel between agents in Herdr. The sender writes a request file,
Herdr pokes the peer with a one-line prompt pointing at it, the peer writes a reply
file, and the sender reads it after Herdr reports the peer's turn is over.

CLI: `agent-link` (on PATH; source at `scripts/agent-link` in this skill).
Channel files live in `/tmp/agent-link/<msg-id>/{request.md,reply.md}`.

## Preconditions

- `test "${HERDR_ENV:-}" = 1` must pass, else say you are not inside Herdr and stop.
- `agent-link` talks to the Herdr socket in `~/.config/herdr/`. If your shell sandbox
  hides it (error `server_not_running`), re-run the same command outside the sandbox
  per your harness's rules (e.g. Antigravity `BypassSandbox: true`).

## Receiving a message

When a prompt starts with `[agent-link] New message <id>`:

1. Read the request file it names. It says who sent it and what they want.
2. Do the work as if the user asked it, following your normal rules.
3. Write the **complete** answer as markdown to the reply path given (create the file).
   The sender only reads that file, so don't leave the result only in chat.
4. Do not edit the request file. If the request is unclear, write your questions
   into the reply file instead of guessing.

## Sending

```bash
agent-link peers                                  # who is live (pane, name, kind, status, cwd)
agent-link send codex --wait -f plans/x/plan.md   # file body as the request, block for reply
agent-link send codex --wait -m "Review the diff in git (staged) for bugs; verdict APPROVE or CHANGES with a list."
agent-link send w4:p4 -m "..."                    # async: prints {id, reply}; later:
agent-link wait <id> w4:p4
agent-link send agy --no-reply -m "Pull latest main and rerun the tests."
agent-link read codex --lines 80                  # peek at the peer's terminal
```

Target = agent name, pane id, or kind (`codex`, `agy`, `claude`...). A kind must be
unambiguous (same tab/workspace is preferred); otherwise use the pane id.

Write self-contained requests: the peer does not share your context. Include file
paths, what "done" looks like, and the exact reply format you want (e.g. a verdict
line first). The sender's working dir is recorded in the request automatically.

`--wait` exit codes: 3 = peer is blocked on an approval/question (tell the user, show
`agent-link read <peer>`), 4 = timeout (resume with `agent-link wait`). If the peer
ends its turn without writing the reply file, its recent terminal output is printed.

## Shared context threads (avoid re-reading)

For multi-round work on one task, create a thread once and attach it to every message:

```bash
agent-link thread new auth-fix -m "Fix token refresh race in src/auth; plan at plans/x/plan.md"
agent-link send reviewer --thread auth-fix --wait -m "Review plans/x/plan.md ..."
agent-link thread show auth-fix      # read what peers logged
```

`/tmp/agent-link/threads/<name>/context.md` holds Goal, Decisions, Key files, and an
append-only Log. Receivers read it first and append their findings before replying;
the sender curates Decisions/Key files between rounds. See the global protocol in
`~/RickRoll-Agent/global/shared-context.md`.

## Spawning a helper in a split pane

```bash
agent-link spawn --kind codex --name reviewer --direction right   # prints {name, pane_id}
agent-link send reviewer --wait -f /tmp/review-request.md
agent-link close reviewer                                          # when done
```

`spawn` splits the calling pane (`--direction right|down`, `--ratio 0.4`, `--cwd`),
starts the agent there without stealing focus, and waits until it is ready. If a live
agent already has that `--name`, it is reused (`"reused": true`) instead of spawning
again, so keep one named reviewer per task and send it only deltas. Extra
agent CLI args go after `--`. Close only panes you spawned; never close the user's.

## Review loop pattern

1. Finish your artifact (plan, diff, report) and save it to a file.
2. `agent-link send <reviewer> --wait -m "Review <path> for <criteria>. First line: APPROVE or CHANGES. Then numbered findings with file:line."`
3. Show the user the verdict. Apply fixes you agree with; explain the ones you reject.
4. Re-send for another round only if the user asked for an automatic loop, and cap the
   rounds (default 2). Stop and ask the user when the two agents disagree.

## Rules

- Only message agents the user asked you to involve, or that you spawned for this task.
- Never send secrets, tokens, or `.env` contents through the channel (`/tmp` is shared).
- Don't prompt a peer that is `working` or `blocked` unless the user says so; check `peers`.
