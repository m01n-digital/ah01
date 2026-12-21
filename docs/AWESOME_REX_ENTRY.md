# Entry for beejmaxx/awesome-rex

Repository for [ah01](https://github.com/m01n-digital/ah01) (pronounced "ahoy").

## One-line entry

```markdown
- [ah01](https://github.com/m01n-digital/ah01) (pronounced "ahoy") - Multi-agent conductor for Rex: one agent conducts Claude Code, Codex and Antigravity workers in visible panes over a plain file bus for code, writing, design, research and everyday projects, with a built-in live checklist board, Kitty Graphics gallery (`ah01 --show`), optional mobile PWA (`ah01 --web`), cross-model review, context handover and `--park`/`--resume-all` to carry identified agent conversations across a Rex restart.
```

A shorter variant, if the list prefers short lines:

```markdown
- [ah01](https://github.com/m01n-digital/ah01) (pronounced "ahoy") - Conduct Claude Code, Codex and Antigravity in visible Rex panes for code, writing, design and research: file bus, live board, terminal gallery, mobile PWA, cross-model review, handover, park and resume.
```

## Pull request

**Title**

```text
Add ah01 (pronounced "ahoy"), a multi-agent conductor for Rex
```

**Body**

```markdown
ah01 (pronounced "ahoy") turns a Rex window into a visible multi-agent team for software engineering as well as
writing, editing, visual design, research and multi-step everyday projects: one agent conducts,
workers run in visible blocks next to it, and they share Markdown files in a run directory.
A local event journal tracks questions, answers, reports and review decisions.

What it does with Rex:
- starts workers with `rex split` without taking the focus, keeps the conductor block wide and
  fits six workers by default in a two-column, three-row grid below the board. Workers beyond
  the configurable limit share a separate tab
- opens a built-in live checklist board at the top right of the window: the Markdown board of the
  run in up to three columns, reloading on every change, with items ticked off by key or mouse
  and questions for the user highlighted
- displays UI screenshots, design drafts, generated images and video posters inline in a reusable
  Kitty Graphics gallery pane below the board (`ah01 --show`), without taking focus or a worker slot
- offers an optional local mobile-first PWA (`ah01 --web`, loopback by default for Tailscale Serve)
  that mirrors Rex's active theme on macOS and lets you chat with running conductors,
  send photos and screenshots, review the gallery and launch new conductors from your phone
- reads worker status from program status records and the event stream, and wakes the conductor
  on a question, a result, a low context level or a worker that ran into its rate limit
- after an unexpected Rex restart or update, `ah01 --resume-all` recovers agents and viewers in the
  restored blocks from run and hook records, even without a prior `--park`
- `ah01 --park` records every session, window and block, plus the conversation id of each agent
  it can attribute unambiguously, and stops the server; `ah01 --resume-all` rebuilds missing
  blocks and resumes every identified conversation in its own block. Where the id is ambiguous
  (for example two agents of the same client in one folder) it is deliberately left empty: the
  park report names the block, and on resume it starts a fresh session instead of a guessed,
  possibly wrong conversation. A block where an agent is already running again without
  confirming its parked conversation (a solo agent started directly as the block's command) is
  never typed into: `--resume-all` reports it as `already_running` and prints the command to
  resume by hand (only a provably empty agy restart is replaced automatically)

It uses only the public `rex` CLI. Python 3.10+, no dependencies, MIT. English and German.

Meant for people who run at least two of Claude Code, Codex and Antigravity on paid plans.
Regular Pro and Plus subscriptions carry everyday projects, because ah01 watches the weekly and
the 5-hour quota of each client and routes work around one that is at its limit; the large Max,
Pro and Ultra plans pay off for heavy all-day use. It is built for real multi-step work (software
engineering, writing and editorial work, visual design, research and complex everyday projects)
with real target checks and independent cross-model review, not for one-shot prompting.
```

## Before opening the pull request

- The repository is public and the README renders.
- The link in the entry points to it.
- The entry sits in the section and in the order the list's contribution rules ask for.
