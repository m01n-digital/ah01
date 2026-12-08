# Design, UI, media and content guide

Applies to branch 5 of `SKILL.md` and public copy; binds all roles.

## 1. Concept gate before mass building or a parallel variant fan-out

`R5` forbids **only reviewer checks on paper plans**, never early user sign-off.
- **Capture templates in full first:** for existing user work or templates, read the relevant core files completely (never guess from file heads; large bodies via read-only scout), actually view or render visual, running or animated templates.
- **No parallel fan-out on an unchecked reading:** even when several proposals or variants are requested, first mirror the constraints derived from the templates and the planned direction in a few lines and get a short go (`$BUS_DIR/decisions.md`) before parallel builders start. Do the same as soon as the user asks what you understood.
- Before new navigation/IA, a new layout, style or a series of pages or assets, get user approval: a brief concept or **1 real reference page** with rendered screenshots (desktop, mobile) via `ah01 --show`.
- Record preferences and exclusions verbatim in `decisions.md` first.

## 2. Template fidelity

- The user's templates and earlier work are a binding frame from minute one, not only once a new draft is approved: never silently reinterpret them, extend them on your own or add elements foreign to them.
- An approved draft, concept image or reference page binds style, graphics, typography and structure; never silently mix ideas from earlier brainstorming back in.
- Any deviation, addition or break in style requires `QUESTION` first.

## 3. Hard material and topical-fit gate

- Image, quote, example and reference project must fit the topic of the page or article.
- Real material missing (project photos, references or primary sources): stop and raise `QUESTION` immediately.
- Never silently pad gaps from a thin prototype pool, stock clichés or unrelated industries.

## 4. Authenticity gate

- Only 100 % genuine recordings, demo videos, screenshots and interactive proof from the real target system.
- Staged dummy runs, externally scripted fake interactions and "no-tools" shortcuts are forbidden.
- Real capture or run blocked: stop and raise `QUESTION` immediately.

## 5. Review: never tech alone

- **Tech (`codex`):** HTTP 200, links, build, `scrollWidth`, JSON-LD, security.
- **Design/content (`[roles]` `design_and_copy`):** UX sense, navigation, image crop and quality, topical fit, editorial tone.
- **User look first, hardening second:** animation, 3D motion, shader/look, game feel, sound or creative prototypes the user feels live in seconds, while AI cannot judge them reliably from stills, 1-fps video or metrics (flag as open review gap for live look): basic check (builds, no crash, preview runs), show at once; before the user's go on direction/motion no performance, CSP, reduced-motion or review loops, full Track 2 hardening only after it, before deploy/handover.
- **Blind review for visuals (UI, design, 3D, images, video):** a fresh reviewer without chat history first inspects only bare result images, **blind** (no self-labelled builder comparison boards), next to the plain approved template, **without** `result-<builder>.md` or the task checklist. The first verdict covers only the overall picture (style, proportions, quality, fit to the template); report, tech metrics and detail checklist follow only if it passes.
- **Critical judgement:** obvious UX, navigation, design or content flaws (duplicate menus, lifeless walls of text, wrong references) always lead to `STATUS: REVISION NEEDED`, even against the builder task.

## 6. Visual inspection before deploy/release

- Before deploy or a live report, inspect real rendered views of new or changed pages yourself (full desktop and mobile, not just partial crops) and show relevant ones via `ah01 --show`.
- **Post-handover visual gate:** never ship unseen UI, design or content live on a tech-only `STATUS: APPROVED` verdict without inspecting real views yourself or confirming explicit user sign-off in `decisions.md`.
- **CMS access:** save login URL, username and password of a new website in the password manager (if configured); report or bus get only the entry and login URL.
- **Public product copy:** release notes, changelogs, README intros and install guides: never a side task of a code release worker. For new features or handbook changes, check the entry points too (README overview, install guide, complete setup and update commands incl. `--install-skill`), review via `text` / `design_and_copy`; inspect release notes and show them to the user before publishing.

## 7. Gallery hygiene

- New round: `ah01 --show --replace PATH...`; `--show` only appends.
- Read votes via `ah01 --gallery list --json` and log them in `decisions.md` (`0 ▲` = new direction, never repeat the rejected style).
- Past 12 items, clean up via `--show --replace`, `--gallery remove` or `--gallery prune --downvoted` (originals stay).
