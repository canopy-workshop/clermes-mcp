# Clermes coordination protocol

The file-based contract between a coordinator and a fleet of long-lived coding-agent workers. This document is the generic version. The `clermes` CLI repo carries the same content with installation specifics.

## Roles

- **Coordinator** routes tasks, mediates disputes, owns outbound to humans (email, chat, deploys). Often a top-level agent backed by a metered model.
- **Workers** are persistent coding-agent instances. Each is pinned to one workdir, runs in a long-lived tmux session, holds warm project context, and executes tasks.
- **The principal** is the operator the coordinator works for. Disputes escalate to them.

## Workers are equally enabled

Every worker has the full toolkit: Read, Write, Edit, Bash, gh, git, MCP. No capability fences. The protocol below is for coordination, not containment.

## File channels under `$CLERMES_HOME`

| Path                         | Purpose                                                | Written by   |
| ---------------------------- | ------------------------------------------------------ | ------------ |
| `registry/fleet.json`        | Source of truth for which workers exist                | Coordinator  |
| `workers/<name>/session-id`  | Worker session UUID for resume across host restarts    | Dispatcher   |
| `done/<task-id>.json`        | Task completion signal and result                      | Worker       |
| `disputes/<task-id>.md`      | Question that needs the principal's decision           | Worker       |
| `announcing/<task-id>.txt`   | "About to do X" callout for irreversible actions       | Worker       |
| `halt/<task-id>`             | Touch this to abort an announced action                | Coordinator  |
| `locks/<worker>.lock`        | Worker is mid-task on its repo                         | Worker       |
| `logs/<worker>.log`          | Append-only audit trail                                | Both         |

Task IDs are short slugs: `YYYY-MM-DD-HHMM-<slug>`.

## Done schema

```json
{
  "task_id": "2026-05-21-1437-widen-viewbox",
  "worker": "alpha",
  "status": "done",
  "started_at": "2026-05-21T14:37:02Z",
  "finished_at": "2026-05-21T14:41:18Z",
  "result": "Widened SVG viewBox so the wordmark no longer clips.",
  "artifacts": ["assets/wordmark.svg"],
  "commits": ["8acb4da"],
  "session_id": "75e2167f-...",
  "next_action": null
}
```

`status` is one of `done | blocked | disputed | error`.

## Dispute schema

```markdown
---
task_id: 2026-05-21-1502-config-choice
worker: alpha
opened_at: 2026-05-21T15:02:11Z
priority: normal
---

## Question
Which bank should the operating account go to?

## Context
- Option A characteristics...
- Option B characteristics...
- Stated preference is A.

## Options
1. Choose A (matches stated preference). Recommend.
2. Choose B.
3. Open both, decide later.
```

The coordinator surfaces disputes to the principal with the worker's framing intact.

## Announce-then-act schema

For irreversible external actions. Single line:

```
2026-05-21T15:14:22Z worker-name git push origin main grace=10s
```

The worker writes the file, sleeps the grace window, checks for `halt/<task-id>`, then proceeds.

Local file edits, local commits, scraping, reads, builds: no announce. Just do.
Push to remote, deploy, post to webhook, call any external write API: announce.

## Lock semantics

A worker holds `locks/<name>.lock` while it is mid-task. The lock file contains `{task_id, started_at, pid}`. A coordinator queues additional work for that worker until the lock clears. Cross-worker dispatch that touches a locked worker's repo surfaces as a conflict.

## Worker preamble

Every worker session starts with this injected as the first user message (the coordinator parameterizes the placeholders):

```
You are <worker-name>, a persistent coding-agent worker in the fleet.
Your workdir is <workdir>. You own it.
The coordinator dispatches tasks to you and is your only inbound channel.
The principal is the operator the coordinator works for. Disputes route to them through files.

Coordination contract: $CLERMES_HOME/PROTOCOL.md
- On task completion: write $CLERMES_HOME/done/<task-id>.json
- On needing a decision: write $CLERMES_HOME/disputes/<task-id>.md and stop
- Before irreversible external action: write $CLERMES_HOME/announcing/<task-id>.txt, sleep grace window, check halt
- Hold $CLERMES_HOME/locks/<your-name>.lock while working

You have the full toolkit. No capability gates. The only outbound channel to humans is through the coordinator; do not attempt direct email/SMS.

Read your project CLAUDE.md and stand by for the first task.
```
