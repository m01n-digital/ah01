# Design, UI, media and content guide (on-demand for conductors)

Read this guide whenever a task touches websites, UI, design, layout, images, video or longer copy (branch 5 of `SKILL.md`). Every rule below binds conductors, builders and reviewers.

## 1. Concept and reference-page gate before mass building

Core rule `R5` forbids **only reviewer checks on paper plans**, never early user sign-off before UI or editorial work.
- Before building new navigation/IA, a new layout or style, or a series of pages or assets, stop and get user approval first.
- Show a brief concept or **1 real reference page** with real rendered screenshots (desktop and mobile) via `ah01 --show`.
- Record preferences and exclusions verbatim in `$BUS_DIR/decisions.md` before mass-building the rest.

## 2. Template fidelity (approved draft beats earlier brainstorming)

- Once approved, a draft, concept image or reference page is binding for style, illustrations or graphics, typography and page structure.
- Never silently mix earlier brainstorming ideas or discarded examples back into the build.
- Any deviation or addition requires `QUESTION` first.

## 3. Hard material and topical-fit gate

- Every image, quote, example and reference project must genuinely fit the topic of the page or article.
- If real material is missing (project photos, case-study references or primary sources), stop and write `QUESTION` immediately.
- Never silently pad gaps from a thin prototype pool, stock clichés or unrelated industries.

## 4. Authenticity gate for demos, screenshots, videos and evidence

- Deliver 100 % genuine recordings, demo videos, screenshots and interactive proof from the real target system.
- Staged dummy runs, externally scripted fake interactions and "no-tools" shortcuts are strictly forbidden.
- If a real capture or run is blocked, stop and raise `QUESTION` immediately instead of faking around it.

## 5. Split review: tech vs. design and content, plus critical judgement

For `web-ui`, design, layouts, images and copy, a pure technical check is never enough.
- **Tech and security (`codex`):** HTTP 200, broken links, build output, `scrollWidth`, JSON-LD and security.
- **Design and content (`[roles]` `design_and_copy`, typically `agy`):** visual craft, UX sense, navigation, image crop and quality, topical fit and editorial tone.
- **Critical judgement over box-ticking:** judge as a real user and designer, not by mechanically ticking off `task-<builder>.md`. Obvious UX, navigation, design or content flaws (duplicate menus, lifeless walls of text, wrong references) always lead to `STATUS: REVISION NEEDED`, even against the builder task.

## 6. Visual inspection before deploy and after handover

- Before deploying or reporting live, inspect real rendered views of new or changed pages yourself (full desktop and mobile views, not just partial crops) and show relevant views via `ah01 --show`.
- **Post-handover visual gate:** never ship an unseen UI, design or content package live on a tech-only `STATUS: APPROVED` verdict without inspecting real views yourself or confirming explicit user sign-off in `$BUS_DIR/decisions.md`.

## 7. Gallery hygiene

- Start each new round with `ah01 --show --replace PATH...`; use `ah01 --show` only to append.
- Read votes with `ah01 --gallery list --json` and log them in `$BUS_DIR/decisions.md` (`0 ▲` = new direction, never repeat the rejected style).
- Once a gallery exceeds 12 items, clean it up via `--show --replace`, `--gallery remove` or `--gallery prune --downvoted` (original files stay untouched).
