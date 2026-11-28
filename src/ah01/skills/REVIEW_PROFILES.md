# Review profiles for ah01 workers and independent reviewers

Every task (`task-<name>.md`) names a `REVIEW PROFILE:` in its header. Builders and reviewers use the preamble and the matching section as a practical guide on the real target system. No theoretical reviews on paper beforehand.

A review always has two real questions at its centre: (1) Does the finished result really meet the user's requirements, without overwriting or damaging existing work? (2) Are all safety questions (data loss, access, servers, secrets) settled? If anything is unclear, write `QUESTION`.

**What is reviewed (all tracks):** the target system and everything a person uses or receives (page, app, data, article, concept, research report, instructions, mail, generated images or layouts). Generated images and other visual assets are inspected directly with your own eyes (for example via `ah01 --show`). One-off helper and check scripts of a run are means, not deliveries: no mock servers, dummies or artificial fixtures are built for them. A defect in them counts only if it produces or hides a wrong state of the target; then the state of the target is measured directly. Otherwise it goes under the verdict as a `NOTE` and does not block `STATUS: APPROVED`.

**Tech review vs. design and content review:** for `web-ui`, design, layouts, images and editorial copy, a pure technical check (HTTP 200, links, build, `scrollWidth`, JSON-LD, security) is never enough. Alongside tech and security (for example `codex`), a design- and copy-strong reviewer (per `[roles]` `design_and_copy`, typically `agy`) explicitly reviews visual craft, UX sense, navigation, images and text quality.

**Real material and topical fit (hard gate):** every image, quote and reference project must genuinely fit the topic of the page or text. When real material is missing (for example real project photos, references or sources for a new service or topic page), write `QUESTION` to the user immediately: never silently pad from a thin prototype pool, unrelated industries or mismatched examples.

**Template fidelity (approved draft beats earlier brainstorming):** once the user approves a concrete draft, concept image or reference page, that exact template is binding (including style, illustrations/graphics and structure). Earlier ideas or examples from previous brainstorming that do not appear in the approved draft must never be silently mixed back in; deviations or additions require `QUESTION` first.

**Authenticity gate (no staged demo or evidence shortcuts):** where real recordings, demo videos, screenshots or verification evidence are required, staged dummy runs, externally scripted fake interactions or "no-tools" shortcuts are strictly forbidden. If the real run is blocked, stop and write `QUESTION` immediately instead of faking around it.

**Critical review, not blind box-ticking:** do not merely tick off mechanically whether `task-<builder>.md` was carried out; judge critically from the perspective of a real user and designer. Obvious UX, navigation, design or content flaws (such as duplicate menus, lifeless walls of text, or topically wrong example projects or images) always lead to `STATUS: REVISION NEEDED`, even when they were written into the builder task.

**Scope (checks follow the change):** what is checked is what the change really touches (`git diff` and the task), plus the quick base check from `brief.md`. Area checks for untouched parts that were already approved are left out in day-to-day work. The full run belongs only to cross-cutting changes to the core, to the time before a release, or to an explicit request by the user.

**Re-review:** only the open defects are checked, without a new search. If the same point is still open after two rounds, the conductor puts it to the user with effort and risk instead of starting a third round.

**Track 1 (routine and unambiguous mini changes, no reviewer):** applies to reversible routine with a fixed tool and to unambiguous mini changes without logic, architecture or security risk (for example verbatim user-supplied copy, a typo or a single value, including an agreed staging or target deploy in one pass). The builder or the conductor applies the profile as a self-check on the real target and writes a `SELF-CHECK:` block into the report (command, result, exit code, HTTP status or delivery receipt). If a check fails or the diff unexpectedly widens into logic, layout or safety, the task becomes track 2.

## Profile: code
- Check the real working tree with `git status` and `git diff` for completeness, file boundaries and unintended side effects.
- Really run the unit, integration or CLI tests that belong to the changed area, as the task names them, plus the quick base check from the brief (`$BUS_DIR/brief.md`), instead of deriving test results from the code or repeating every untouched suite.
- For code that stays (repository, tool, hook, skill), check edge cases, error paths, backward compatibility and clean handling of resources and state, for cases that can occur in real use.
- Make sure no debug artefacts, unchecked placeholders, dead code paths or foreign file changes remain.
- For scripts, hooks and CLI tools also verify executable permissions, exit codes and real command line calls.
- Compare the behaviour with the acceptance criteria of the task and document the commands you ran in the report.

## Profile: text
- Read the whole text word by word as a critical editor, including headings, subheadings, lists, captions and meta texts.
- Verify every factual claim, date, proper name and technical term against the sources named in the task and the real project files.
- Remove dictation errors, spoken stage directions and internal bracketed remarks from the text.
- Aim for natural, confident language without filler phrases and without stiff official or advertising tone.
- Check that tone, form of address, structure and length fit the purpose exactly (documentation, creative writing, editorial article, research report, concept, everyday document or mail).
- If the deliverable includes generated images, diagrams or other visual assets, inspect them directly (for example via `ah01 --show`) instead of judging them from file names or prompts.
- Verify that every quote, example, reference project and image genuinely fits the topic; if real material or sources are missing, stop and write `QUESTION` immediately instead of silently padding with generic or unrelated examples.
- Judge critically as a real reader and editor rather than ticking off the builder task mechanically: lifeless walls of text, topical mismatches or obvious structure and content flaws always lead to `STATUS: REVISION NEEDED`, even if the task asked for them.
- Never rely on regex, hash or string searches alone: technical script checks do not replace a complete editorial read.

## Profile: web-ui
- Open and check the real browser view in several viewport widths (desktop and mobile) instead of only reading the source. After a targeted change to single pages or components, check exactly those views and any directly affected neighbours instead of clicking through every unchanged page again, and filter recurring check scripts to them.
- Match the visual character of the agreed reference (layout rhythm, typography, use of space, header and footer, interactive elements).
- Look at every embedded image at 100 % zoom with your own eyes for a clean crop and visible detail.
- Accept only cleanly cropped images: no cut-off parts of a neighbouring image or element at the edge, and no stray borders or frames left over from the source.
- Tolerate no mock-up or template leftovers, no foreign designer or template names, no placeholder text and no watermarks.
- Make sure no image appears twice by accident, and that image sizes and proportions fit their content: detailed images get enough room instead of being crammed into a crowded grid of thumbnails.
- Check that every image, quote and reference project truly matches the topic of the page; if real project images or references are missing, stop and write `QUESTION` immediately instead of silently filling gaps from a thin prototype pool or unrelated industries.
- Stay strictly faithful to the approved draft, concept image or reference page (style, illustrations/graphics and structure): never silently mix back earlier brainstorming ideas or examples; any deviation or addition requires `QUESTION` first.
- Accept only genuine recordings, demo videos, screenshots and interactive proof: never staged dummy runs, externally scripted fake interactions or "no-tools" shortcuts; if a real capture or run is blocked, write `QUESTION` immediately.
- A pure technical check (HTTP 200, links, build, `scrollWidth`, JSON-LD, security) is never enough: judge critically as a real user and designer, not by ticking off `task-<builder>.md`. Obvious UX, navigation, design or content flaws (such as duplicate menus, lifeless walls of text, or mismatched example projects) always lead to `STATUS: REVISION NEEDED`, even if the builder task asked for them.
- Check every link, form and interactive element by really using it.

## Profile: app-build
- Only the native target runtime from `$BUS_DIR/brief.md` counts (for example the engine's editor and play mode, an app bundle or a store build).
- Do the real build, the quick base check and only the app test runs that belong to the changed areas, as the brief defines them, and check compilation, logs and runtime behaviour for errors. Do not walk through untouched views or wizards by reflex. If a recurring local UI check script always renders every window or page, filter it to the changed view, or add an area filter when the need recurs, instead of running the complete pass every time.
- Accept visual or interactive changes on the basis of real screenshots, recordings or test runs of the running original application.
- Never build or accept a separate HTML, web or canvas replica as a substitute for the preview of a native app or game.
- Never deliver or accept staged dummy runs, externally scripted fake interactions or "no-tools" shortcuts where real recordings, demo videos, screenshots or verification runs are required; if the real run is blocked, stop and write `QUESTION` immediately.
- Respect the project's protection rules from the brief (for example test runs without sound, no bot runs against live leaderboards).
- If the native build or preview path is blocked or unclear, stop and write `QUESTION` instead of falling back on a dummy.

## Profile: server-live
- Before every change to production servers, configurations or databases, make a verifiable backup of the affected files or states.
- Keep the intervention minimal and exactly within the approved scope; carry out irreversible actions only after the user's explicit approval.
- After the change, clear the relevant caches deliberately and check the real live response from outside.
- Check server logs, HTTP status codes, TLS and DNS behaviour and the visible page output right after the intervention.
- Document the exact change command, the location of the backup and the concrete rollback path in the report.
- Never put secrets, passwords or private keys in plain text into reports, logs or tasks.
