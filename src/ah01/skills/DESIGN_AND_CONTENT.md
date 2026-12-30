# Design, UI, media and content guide

Applies to branch 5 of `SKILL.md` and public copy; binds all roles. Review scope and proportionality: `REVIEW_PROFILES.md`.

## 1. Concept gate before mass building or a variant fan-out

- **Capture templates in full first:** read the core files of user work in full (never guess from file heads; large bodies via read-only scout), actually view or render visual, running or animated templates.
- **No parallel fan-out on an unchecked reading:** mirror frame and direction briefly and get a short go (`$BUS_DIR/decisions.md`) before parallel builders start.
- New navigation, layouts, styles or series only after approval of a brief concept or **1 real reference page** (desktop and mobile screenshots via `ah01 --show`). Preferences verbatim in `decisions.md`.
- **One core field first for copy:** for profile, about-us or promotional copy show exactly **1 central text field** in one language and get it approved first, only then further fields, translations, preview cards.
- **Lean copy tasks, no checklist dictation:** briefly user goal, reader, source for facts and voice, real taboos, without pre-written sentences, paragraph corsets, long lists of bans. Criticism of approved copy: smallest fix, no rewrite. After two rejected versions of the same thing first settle direction and a sample paragraph with the user instead of writing the next, longer list of bans.

## 2. Template fidelity

- The user's templates bind from minute one: never silently reinterpret them, extend them on your own or add foreign elements.
- Approved drafts bind style, graphics, typography and structure; never silently mix ideas from earlier brainstorming back in. Deviate only after `QUESTION`.
- **No patching the old build:** when a newly approved draft changes structure, camera, space or layout, rebuild cleanly from the template, never silently patch the old one.

## 3. Hard material and topical-fit gate

- Image, quote, example and reference must fit the topic of the page or article.
- Real material missing: stop and raise `QUESTION` immediately; never pad from a thin prototype pool, stock clichés or unrelated industries.

## 4. Authenticity gate

- Only genuine recordings, screenshots and proof from the real target; staged dummy runs, scripted fake interactions and "no-tools" shortcuts are forbidden.
- Real capture or run blocked: stop and raise `QUESTION` immediately.

## 5. Review: never tech alone

- **Tech:** build, links, `scrollWidth`. **Design/content (`design_and_copy`):** UX, navigation, image crop, topical fit, copy quality.
- **User look first, hardening second:** for animation, 3D, look, game feel, sound and prototypes build only the bare base image (structure, camera, proportions) fast, run the base check (builds, no crash, runs), with an approved template the blind check below, then show it early. Never silently finish everything up front: no variants, times of day, weather, mobile or poster series, no code hardening and no performance, CSP or review loops before the user's go. Never sign off feel and taste from stills; report them as an open review gap.
- **Blind review for visuals:** before showing it, exactly **1 short blind template check**: a fresh reviewer first sees only bare result images next to the approved template, without report and checklist, and catches gross deviations (perspective, proportions, patched old build); details follow after that.
- **Critical judgement:** duplicate menus, lifeless walls of text, unclear, cryptic or context-free sentences, wrong references are `STATUS: REVISION NEEDED`, even against the builder task.

## 6. Visual inspection before deploy/release

- Inspect rendered new or changed pages yourself (full desktop and mobile, not just partial crops) and show relevant ones via `ah01 --show`; read text pages in full as a visitor with the language role from `[roles]`, after revisions too, never just the diff.
- **Post-handover visual gate:** never ship unseen or unread work live on a tech-only `STATUS: APPROVED`; inspect it yourself or get user sign-off first.
- **CMS access** of new websites goes into the password manager (if configured); report and bus get only the entry and login URL.
- **Public product copy:** release notes, README intros and install guides are never a side task of a code release worker: check the entry points and complete setup and update commands incl. `--install-skill` (`text` / `design_and_copy`), show them to the user before publishing.

## 7. Gallery hygiene

- New round: `ah01 --show --replace PATH...`; `--show` only appends.
- **Gallery lock:** on `STATUS: REVISION NEEDED` never show rejected or sorted-out results anyway or wave them through as a proposal, even when empty-handed; have them fixed or searched anew first.
- Log votes from `--gallery list --json` in `decisions.md` (`0 ▲` = new direction, never repeat the rejected style).
- Past 12 items: `--replace`, `--gallery remove` or `prune --downvoted` (originals stay).
