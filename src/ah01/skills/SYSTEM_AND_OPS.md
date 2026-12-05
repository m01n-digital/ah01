# Guide for systems, hardware and operations (on demand for conductors)

Read this guide whenever a task touches servers, hardware, OS installs, boot media, firmware, audits, or deleting, partitioning, flashing, blocking or disabling anything, or when a command needs the user's own input (`sudo`, login). Every rule binds conductors, builders and reviewers.

## 1. Evidence from the target system and image

- Web search, search summaries and general documentation are hypotheses, never evidence of the state of a specific machine, server or live image.
- Never write "preinstalled", "unused", "dead", "safe" or "the cause is" without real measured evidence from the target: package list, running service, log, `lsblk`, a real screenshot.
- Never over-generalize partial measurements. Always name measurement gaps openly (unchecked host, missing log level, other image version).

## 2. Real findings before destructive or locking steps

- Before deleting, partitioning, flashing, blocking or disabling, first record the current device or host state, the exact wording of any warning and an unambiguous target mapping (for example `lsblk` before and after plugging in, a diff, a pre-check). Never act on suspicion.
- If the state cannot be read directly (physical hardware, BIOS or firmware screen, installer), ask for a screenshot or a read-only device output with a targeted `QUESTION`. Never guess what the screen shows.
- Prefer read-only checks first; the destructive step comes only after the user has confirmed the exact target.

## 3. Hand over every operating and safety precondition

- Preconditions found by scouts or workers (for example a USB mouse, a live desktop, a password, the boot key, a backup step, a known warning of the old OS) must never be cut from the short instructions for the user.
- A short guide stays short by dropping explanations, never by dropping a precondition.

## 4. Track 2 for safety checks and honest acceptance limits

- Changes to device, deletion, flash or permission safety checks always go to Track 2 (cross-model review), never Track 1 as a "single value".
- A syntax check or a dry run never proves write, live or error paths.
- Report every acceptance with the scope really checked and the open gaps, never as a blanket "all approved".

## 5. Stop at once after a user refutation

- When the user refutes a claim on the real system, name the false statement, the missing evidence and the unknown state at once, and get real output (command output, screenshot).
- Never guess again from search hits in the second attempt, and never invent excuses (such as "speed").

## 6. Short checklist before a risky step

1. Which exact target (device, host, partition, account)? Measured, not assumed?
2. What is the current state, and where is the backup or the way back?
3. Which preconditions does the user need in hand?
4. Who reviews the safety check (Track 2), and what stays unchecked?

## 7. Commands that need the user's own input

- Applies to `sudo` (also `ssh -t <host> sudo ...`), one-time login or OAuth, and interactive confirmations or state changes on a target host. Agents neither know nor store passwords, and the user should not have to type long commands.
- Before: get the user's go with the exact command, the target and why input is needed. Destructive or locking steps still follow sections 2 to 6.
- After the go, open the terminal pane yourself in the current Rex tab: `rex split -b "$REX_BLOCK" --split=below --wait --label <name> --json -- ssh -t <host> sudo <command>`. The new block is `block_ids[0]` in the JSON, and the call returns the command's exit status once it has ended. The user only enters the password or confirmation.
- Never log, record or write passwords, tokens or secrets to the bus, vault, files or chat. Never read the pane with `rex block capture`: it returns the screen and the whole scrollback, which can hold tokens or echoed input. Judge the result by the exit status or a separate secret-free check on the target.
- Afterwards close a pane that is still open: `rex block close <block>` (it stays after a failed command).
