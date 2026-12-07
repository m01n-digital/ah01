# Design, UI, media and content guide (on-demand for conductors)

Read it whenever a task touches websites, UI, design, layout, images, video, longer or public copy (branch 5 of `SKILL.md`). Every rule binds conductors, builders and reviewers.

## 1. Concept and reference-page gate before mass building or a parallel variant fan-out

Core rule `R5` forbids **only reviewer checks on paper plans**, never early user sign-off before UI or editorial work.
- **Capture templates in full first:** for existing user work or templates, read the relevant core files completely (never guess from file heads; send a read-only scout for a large body) and actually view or render visual, running or animated templates.
- **No parallel fan-out on an unchecked reading:** even when several proposals or variants are requested, first mirror the constraints derived from the templates and the planned direction in a few lines and get a short go (`$BUS_DIR/decisions.md`) before parallel builders start. Do the same as soon as the user asks what you understood.
- Before new navigation/IA, a new layout, style or a series of pages or assets, get user approval first: a brief concept or **1 real reference page** with real rendered screenshots (desktop and mobile) via `ah01 --show`.
- Record preferences and exclusions verbatim in `$BUS_DIR/decisions.md` before building the rest.

## 2. Template fidelity

- The user's templates and earlier work are a binding frame from minute one, not only once a new draft is approved: never silently reinterpret them, extend them on your own or add elements foreign to them.
- An approved draft, concept image or reference page binds style, graphics, typography and structure; never silently mix ideas from earlier brainstorming back in.
- Any deviation, addition or break in style requires `QUESTION` first.

## 3. Hard material and topical-fit gate

- Image, quote, example and reference project must fit the page's topic.
- Real material missing (project photos, references or primary sources): stop and raise `QUESTION` immediately.
- Never silently pad gaps from a thin prototype pool or unrelated industries.

## 4. Authenticity gate for demos, screenshots, videos and evidence

- Only 100 % genuine recordings, demo videos, screenshots and interactive proof from the real target system.
- Staged dummy runs, externally scripted fake interactions and "no-tools" shortcuts are forbidden.
- Real capture or run blocked: stop and raise `QUESTION` immediately, no workarounds.

## 5. Split review: tech alone is never enough

- **Tech and security (`codex`):** HTTP 200, links, build, `scrollWidth`, JSON-LD.
- **Design and content (`[roles]` `design_and_copy`, usually `agy`):** visual craft, UX sense, navigation, image crop and quality, topical fit, editorial tone.
- **Blind review for visuals (UI, design, 3D, images, video):** a fresh reviewer without chat history inspects **blind first** only bare result images (no self-labelled builder comparison boards) next to the plain approved template, **without** `result-<builder>.md` and the task checklist. The first verdict covers only the overall picture (style, proportions, quality, fit to the template); only then come the report, tech metrics and detail checklist.
- **Critical judgement over box-ticking:** judge as a real user and designer. Obvious UX, navigation, design or content flaws (duplicate menus, lifeless walls of text, wrong references) always lead to `STATUS: REVISION NEEDED`, even against the builder task.

## 6. Visual inspection before deploy, release and after handover

- Before deploying or reporting live, inspect real rendered views of new or changed pages yourself (full desktop and mobile, not just partial crops) and show relevant ones via `ah01 --show`.
- **Post-handover visual gate:** never ship an unseen UI, design or content package live on a tech-only `STATUS: APPROVED` verdict without inspecting real views yourself or confirming explicit user sign-off in `$BUS_DIR/decisions.md`.
- **CMS access:** For a new website with a CMS password, save login URL, username and password in the password manager (if configured); in the report or bus give only the entry and login URL, never plaintext.
- **Public product copy:** release notes, changelogs, README intros and install guides are product copy, never a side task of a code release worker. For new features or handbook changes, check the entry points too (README overview, install guide, complete setup and update commands incl. `--install-skill`), review via `text` / `design_and_copy`; inspect release notes and show them to the user before publishing.

## 7. Gallery hygiene

- New round: `ah01 --show --replace PATH...`; `ah01 --show` only appends.
- Read votes via `ah01 --gallery list --json` and log them in `$BUS_DIR/decisions.md` (`0 ▲` = new direction, never repeat the rejected style).
- Past 12 items, clean up via `--show --replace`, `--gallery remove` or `--gallery prune --downvoted` (originals stay).
