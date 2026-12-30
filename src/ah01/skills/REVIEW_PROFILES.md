# Review profiles for ah01 workers and reviewers

Every task names a `REVIEW PROFILE:`; this preamble and the matching section apply, checked on the real target system.

**Rule 1: proportionality, no review circus.** Check the real risk of the change, not the universe: `git diff`, the task and the base check from `brief.md`. No repeated full builds of the same state across builder, reviewer and deployer; taking over or deploying an already reviewed state = backup of the affected data, apply, short live smoke (no inventories of untouched folders, no route matrices). `STATUS: REVISION NEEDED` only for real function, data-loss, security, layout or material defects; wording wishes in side docs, style questions and constructed lab edge cases never block, at most a short `NOTE` under `STATUS: APPROVED`; unclear or context-free sentences on public pages are a defect; in profile, about-us and promotional copy (profile `text`) so are a false picture of the person/company, wrong weight or an off tone (`STATUS: REVISION NEEDED`, not a style `NOTE`). Local tryouts, prototypes, animation, 3D, game feel: only the bare base image (structure, camera, proportions) built fast, base check (builds, no crash, runs), with an approved template exactly 1 short blind template check (perspective, proportions, patched old build; also in Track 1), then show early; never silently finish everything, no hardening or release loops before the user's go. Full run only for core changes, before a release or on request. Re-checks cover only the open defects (public text pages: plus the full text); after two rounds the user decides.

**Track 1 (no reviewer):** routine, unambiguous mini changes, config updates, local tryouts, taking over or deploying reviewed states with a backup, plus bounded, reversible local logic fixes with a hard target test (bug: same test red before, green after). 1 worker or the conductor checks on the target: gap-free `SELF-CHECK:` (command, result, exit code or HTTP status). Logic fix: the conductor personally checks, also after a handover, the patch vs. the task state incl. new files and the target proof; never on deleting, cleaning up/overwriting data, path/symlink/file system boundaries, permissions/auth/secrets, core architecture/interfaces, layout/design/media/public copy, servers/live/deploy, devices/flash. Unclear consequences, a patch too big, failure, a proof gap or scope growing into device, deletion, flash or permission safety checks -> Track 2.

**Host safety (never stop the host Rex server):** never `rex server stop`, `rex server restart`, `ah01 --park` or kills against it or other sessions. An own demo Rex server ends only through its own verified demo PID with `kill` (not `rex server stop`, which ignores `REX_SERVER` without `-S`).

**Preview:** check images and assets with your own image or read tool and name the paths. Never open Preview or system viewers (`open`, `xdg-open`) unasked.

**Evidence first:** never guess: "unused", "dead", "safe" or "deletable" only with real measured evidence from the live system, never from gut feel, a scanner hint, the web or docs. Never over-generalize partial measurements, name measurement gaps briefly; `STATUS: APPROVED` names the checked subject, and a dry run never proves write, live or error paths. Agents prove, fix and verify reproducible defects themselves (logs, traces) instead of selling code guesses as the cause or making the user test.

**Real material and template fidelity:** Real material missing or the run blocked: `QUESTION` at once; never pad from a thin prototype pool or unrelated industries, no staged dummy runs or "no-tools" shortcuts; never silently mix earlier brainstorming back in. A new draft changes structure, camera, space or layout: rebuild from the template, no patching the old build.

**Critical, not box-ticking:** check against the user's goal, `brief.md`, `decisions.md` and the real product, even against the builder task; obvious nonsense (duplicate menus, lifeless walls of text, wrong examples) is `STATUS: REVISION NEEDED`. **Blind look for visuals:** a fresh reviewer first sees only the bare result images next to the approved template, without report, task and builder comparison boards, and judges the overall picture; report and details follow only after that. Never report motion feel, timing, game flow, sound or taste as passed from stills or 1-fps video; name them as an open review gap for the user's live look.

**Tech and design:** for UI, design, images and copy, a `design_and_copy` reviewer checks design, UX and copy alongside tech (`scrollWidth`, links, build). Public release notes, README and install guides: profile `text`, to the user before publishing.

## Profile: code
- `git status`/`git diff`: complete, file boundaries kept, no debug leftovers or foreign changes.
- Run the tests that fit the diff plus the base check for real and name them in the report.
- Edge cases, error paths, backward compatibility.
- Scripts, hooks, CLI: real call, exit code, executable bits.
- Before `STATUS: REVISION NEEDED`: can the finding occur in real use? Lab case/trade-off -> `NOTE`. Existing tests weakened or deleted?

## Profile: text
- Read it all as a critical editor; check facts, dates and names against the sources.
- **As a real reader:** Are the picture of the person or company, the weight and the tone right? Would a real reader take it seriously? Duplicate openings, overloaded paragraphs or a no -> `STATUS: REVISION NEEDED`, even against the task.
- Remove dictation errors, spoken stage directions and internal brackets; natural language, tone fit for the purpose.
- Release notes, README, install guide from the user's point of view: new feature explained, setup and update commands complete (incl. `--install-skill`); anything essential missing -> `STATUS: REVISION NEEDED`.
- After revisions read the finished full text again for clarity, not just the diff; missing evidence -> `QUESTION`.

## Profile: web-ui
- Changed views for real in the browser (desktop and mobile) plus a quick smoke of direct neighbours, not every page, link and form; public text pages: read the whole visible text as a visitor for clarity (language role per `[roles]`).
- Match the reference and the approved template; deviate only after `QUESTION`.
- New images at 100 %: clean crop and visible detail, no mockup leftovers, watermarks or duplicates.
- Animation, 3D, look, game feel: user look first, hardening second (rule 1; feel as open review gap).

## Profile: app-build
- The native target runtime from `brief.md` decides; no HTML or canvas rebuild.
- Real build, base check, only the check runs of the changed areas; filter check scripts to the changed view.
- Sign off from real screenshots or recordings of the running app; blocked -> `QUESTION`.
- Animation, 3D, look, game feel: user look first, hardening second (rule 1; feel as open review gap).

## Profile: server-live
- First a targeted backup of the affected files or states; minimal change, irreversible steps only after approval.
- Before asking to approve a server configuration change: measured evidence from the real host, the exact configuration diff, a pre-check (syntax test on a copy); never on a guess.
- Afterwards clear caches and run a short live smoke from outside (status, logs, TLS/DNS), no full inventory.
- Report: command, backup location, rollback path; never secrets in plain text.
- New CMS: access in the password manager (if configured); report and bus get only the entry name and login URL.

## Profile: research
- Read-only: no change to the repo, the target system or accounts, drafts only in the report.
- Answer the task's question, every claim with a real source (file:line, command output, dated link); name measurement gaps and unverified assumptions openly.
- Options with trade-offs, a recommendation only with evidence; open choice -> `QUESTION`.
- **Vendor and service choice:** compare several serious alternatives, reliability and fit before cheap/free. Search specifically for the negative: real outages, developer criticism (issues, forums, independent tests), regional/language fit, cost traps (minimum top-up, billed failed requests, expiry, refunds), trustworthiness; vendor and price pages are no proof of quality. Before any account/deposit and code, define a broad practical test on real project and edge cases against real results; early junk data or wrong regions = failed, not a case for patching.
