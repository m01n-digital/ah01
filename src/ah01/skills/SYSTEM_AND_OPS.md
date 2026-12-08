# Guide for systems, hardware and operations

Read it when a task touches servers, hardware, OS installs, boot media, firmware, audits, deploys or deleting, partitioning, flashing, blocking, or when a command needs the user's own input (`sudo`, login). Binds all roles.

## 1. Evidence from the target system

- Web search and docs are hypotheses, never evidence of the state of a specific machine, server or live image.
- Never write "unused", "dead", "safe" or "the cause is" without real measured evidence from the target (package list, service, log, `lsblk`, screenshot). Never over-generalize partial measurements, name measurement gaps openly.

## 2. Findings before destructive steps

- Before deleting, partitioning, flashing, blocking or disabling, record state, warning wording and an unambiguous target mapping (`lsblk`, diff, pre-check). Never act on suspicion.
- Not directly readable (BIOS, installer, hardware): ask for a screenshot with a `QUESTION`, never guess. Check read-only first; the destructive step comes only after the user has confirmed the target.

## 3. Proportionate deploys

- A targeted backup of the affected data and a short live smoke on the target are enough.
- No inventories of foreign or untouched folders, no repeated full builds of the same state in one deploy.

## 4. Preconditions and Track 2

- Required preconditions (USB mouse, live desktop, password, boot key, backup step, known warning) must never be cut from the short instructions for the user: a guide gets short by dropping explanations, never preconditions.
- Changes to device, deletion, flash or permission safety checks go to Track 2 (cross-model review). A dry run never proves write, live or error paths; every acceptance names the checked scope and open gaps.

## 5. Stop after a refutation

- When the user refutes a claim, name the false statement, the missing evidence and the unknown state at once and get real output; never guess again, no excuses.

## 6. Short check before a risky step

Exact target measured? State and way back (backup)? Preconditions in the user's hand? What stays unchecked?

## 7. Commands that need the user's own input

- Applies to `sudo` (also `ssh -t <host> sudo ...`), one-time login, OAuth or interactive confirmations. Agents neither know nor store passwords, and the user does not type long commands.
- First get the user's go with the exact command, target and reason; destructive steps still follow section 2. Then open the pane yourself: `rex split -b "$REX_BLOCK" --split=below --wait --label <name> --json -- ssh -t <host> sudo <command>`. The new block is `block_ids[0]` in the JSON, and the call returns the exit status; the user only enters the password or confirmation.
- Never log secrets or write them to the bus, vault, files or chat. Never read the pane with `rex block capture` (it returns the whole scrollback); judge the result by the exit status or a secret-free check. Afterwards close a pane that is still open: `rex block close <block>` (it stays after a failure).
