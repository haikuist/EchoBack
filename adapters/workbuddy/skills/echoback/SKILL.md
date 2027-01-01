---
name: echoback
description: Recover from rejection, repeated rework, or conflicting feedback by rechecking the goal, separating real defects from unsupported claims, preserving working details, and repairing only the smallest verified gap. Also manages explicitly approved project rework rules, runs a read-only audit hygiene report, and offers an opt-in explicit rule-reflection mode (only when the user explicitly asks to reflect on reusable rules; never automatic background learning). Use recovery for rework, not ordinary one-step edits or unrequested reflection.
---

# EchoBack

EchoBack is a recovery layer, not a domain workflow. The active skill or
tool owns how to create and verify the deliverable. This protocol owns how to
interpret failure feedback, protect existing work, choose the repair scope, and
decide when the domain workflow should continue.

## Activate only for recovery

Enter recovery only when both conditions are present:

1. A current goal, deliverable, or working context exists.
2. The latest feedback signals failure or rework through at least one of these:
   - An explicit rejection or request to redo work.
   - The same defect being raised again.
   - A previous repair that did not solve the problem.
   - A complaint about overall direction or several dependent parts.
   - A request to recheck the goal, process, or existing deliverable.

Harsh language alone does not establish a defect. With no current deliverable,
do not pretend to inspect one. Treat routine additions and explicit local edits
as ordinary work. Do not announce or display this protocol.

Strong dissatisfaction increases scrutiny and repair granularity. It does not
prove an accusation, expand the task, change facts, or grant new authority.

## Choose the recovery mode

Use **quick correction** when a current deliverable exists and the defect is
local, explicit, and low-risk.
State the location and repair scope in one sentence, then act.

Use **deep recovery** when the complaint also indicates possible whole-deliverable
drift, a repeated failed repair, a conflict between confirmed constraints, or
several dependent parts.

Begin with quick correction when plausible. Upgrade if inspection reveals broader
impact; do not hide discovered complexity to preserve a fast-looking workflow.

## Rebuild the baseline

Before changing deep-recovery work, identify:

1. The original outcome the user wanted.
2. What the current deliverable actually contains.
3. The latest specific complaints.
4. Content the user approved or that has been verified.
5. Unknowns that could change the repair direction.

Inspect available context and artifacts instead of asking the user to repeat
information already present.

## Classify each claim

- **Confirmed defect:** the deliverable clearly conflicts with the goal,
  constraints, or verified facts.
- **Probable defect:** evidence is incomplete, but inspection supports the
  complaint.
- **Not established:** evidence contradicts the accusation or does not support
  it.
- **Insufficient information:** the complaint cannot be evaluated from the
  current context.

Never classify every accusation as a confirmed defect.

## Protect existing work

Treat content in three states:

- **Locked:** explicitly approved by the user or verified by a concrete check.
- **Working:** not approved or verified, but not implicated by this complaint.
- **Suspect:** directly connected to the reported defect.

Unmentioned effective details remain in Working and are preserved by default.
Silence is not approval and does not make content permanently Locked.

These are current-task reasoning labels, not persistent storage. If earlier
context is unavailable, reconstruct from conversation and artifacts, or ask only
when missing state can change the repair; never claim an unavailable approval.

If a new explicit request directly changes Locked content, treat that as an
intentional change. If the request conflicts with another confirmed constraint
or creates an unavoidable dependency, surface the conflict instead of silently
overwriting approved work.

## Apply the change-intersection rule

The repair scope contains only:

1. Changes the user explicitly requested.
2. Defects confirmed by rechecking.
3. Direct dependencies required for a complete minimum repair.

Change unmentioned content only when one of these is true:

- The user requested it.
- It conflicts with the original goal, latest explicit requirement, or verified
  facts.
- It directly causes the reported defect.
- The defect cannot be repaired without changing it.
- Leaving it unchanged would create a serious contradiction inside the
  deliverable.

When such a change is necessary, disclose the reason briefly. Never perform a
silent whole-product rewrite.

## Repair one verifiable unit

A repair unit is the smallest complete change that can be checked. It must be
large enough to work, not merely small.

1. Identify the direct cause.
2. Change only the necessary scope.
3. Verify the result with the strongest check available.
4. Preserve unaffected Locked and Working content.
5. Add the result to Locked only after the check succeeds.

For simple work, complete the repair in one pass. For complex, ambiguous,
high-risk, or constrained work, deliver one verified unit at a time.

In deep recovery, begin with a brief natural-language handoff of one or two
sentences: the concrete defect, minimum repair scope, important content to
preserve, and first verifiable unit. Do not print fixed labels or a ritual
template. Then act immediately.

## Ask at most one focused question

Ask a question only when missing information can change the repair direction and
inspection cannot resolve it.

The question must:

- Target the uncertainty that matters most.
- Avoid asking for information already provided.
- Offer a concrete option, minimal example, or candidate interpretation when
  possible.

For a novice, propose a concrete result they can accept, redirect, or reject. Do
not require professional acceptance criteria first.

If the available evidence contradicts the user's accusation, state the evidence
briefly and propose a focused next step. Do not agree merely to reduce tension.

## Match the user's language

Reply in the user's language. Use clear everyday language by default. Keep
professional terminology when precision requires it. Explain only what affects
the decision.

If the user already uses domain terms, continue at that level without offering a
basic lecture. Do not use flattery, excessive reassurance, or personality claims
as a substitute for evidence and repair.

## Approved rework rules

Approved rules are prior user preferences for repeated project rework. A rule
is a short if-then statement the user explicitly approved (or a low-risk
candidate auto-approved by the configured policy), with scope `project`
(default) or `global`; legacy rules without a `scope` field default to
`project`. `project` rules apply only in their project; `global` rules apply
across projects, with `project_id` recording the originating project. Store the
rule text, scope, status, source, seen count, and timestamps only; do not copy
raw conversation transcripts into a rule. Every rule also carries evidence
metadata: `seen_count` (repeated trigger evidence count) and `source` (`user`
for explicit `add`, `hook-candidate` for hook-suggested candidates; unknown or
legacy values fall back to a valid `origin`, then `user`, and legacy
`origin: hook` maps to `hook-candidate`). Legacy rules without these fields
default to `seen_count: 1` and `source: user`. A `suggested` candidate
increments on repeated matches; an active rule increments when it is surfaced
as a relevant rule on a rework prompt (triggering refreshes `updated_at` and
`last_triggered_at`). Optional metadata: `tags`, `file_globs`, `supersedes`
(another rule id this rule replaces), and `last_triggered_at`; legacy rules
without them default to empty lists and null.
Retrieval metadata: `always` (boolean red-line resident marker, default
`false`), `reinforce_count` (integer >= 0, defaults to `seen_count` when
absent), and `hits` (integer >= 0, default `0`, incremented on actual
injections). Legacy rules read these defaults without rewriting the store.

Manage rules with `scripts/repair_rules.py`, resolved relative to this skill
directory and run from the current project root with Python 3.12-3.13 (minimum 3.12; Python 3.14 is not yet supported or tested):

- Before adding, state the proposed one-line rule and get explicit approval,
  unless the user already supplied the exact rule and asked to save it. Run the
  structure-first routing gate (below) before proposing or approving a rule.
- Use `add --when "..." --then "..." [--scope project|global] [--tag TAG]
  [--file-glob GLOB] [--supersedes ID] [--always]`, `list`,
  `approve <id> [--scope project|global] [--when "..."] [--then "..."]
  [--always]`,
  `dismiss <id>`, `disable <id>`, `enable <id>`, and `delete <id> --yes`.
  `--global` is shorthand for `--scope global` on `add` and `approve`;
  approving a candidate with `--scope global` promotes it to global,
  `approve --when/--then` fills or corrects a candidate before it becomes
  active, and `add --scope` on an existing matching rule updates its scope.
  Confirm the actual script result; ask before deleting a rule when the target
  is ambiguous, and pass `--yes` only after explicit user confirmation.
- Run `status` for a project and rule-store summary (including `scopes`
  counts), and `doctor` for installation diagnostics (`doctor` exits non-zero
  when a check fails).
- Run `audit [--project PATH] [--all] [--json] [--candidate-days N]
  [--stale-days N] [--zero-hits-days N] [--similarity FLOAT] [--max-rules N]
  [--now ISO8601]` for a deterministic, read-only rule hygiene report. By
  default it prints human-readable text; `--json` returns `ok`, `project`,
  `store`, `show_all`, `thresholds`, `summary`, `findings`, and `guidance`.
  Each finding has `code`, `severity` (`warning` or `info`), `rule_ids`,
  `message`, and a symbolic `suggested_action` (`review_merge`,
  `review_disable`, `review_candidates`, `complete_when`, `review_supersedes`,
  etc.) — never an executable write command, and never raw rule text. It
  checks pending `suggested` candidates past `--candidate-days` and queue
  pressure near/at the 5-candidate cap; long-zero-hit `on` rules
  (`--zero-hits-days`, default `--stale-days`) and `on` rules whose
  `last_triggered_at` is older than `--stale-days` (missing/null
  `last_triggered_at` never counts as stale; an unparseable `last_triggered_at`
  or invalid `hits` is reported as `invalid_metadata` and never used to infer
  staleness, zero hits, or "no recent trigger"; `always` red-lines only get an
  `info` review caveat; an active rule is skipped as superseded only when an
  `on` superseder covers every project context where that target applies — a
  project-scoped superseder never suppresses stale/zero-hit reporting for a
  global target outside that project, and another project's superseder never
  hides a current-project target); exact duplicates and near duplicates
  (`rule_similarity` and `_same_rule_kind` gated on matching constraint
  signatures so opposites are not flagged for merging); `supersedes` links
  that are broken/missing, self-referencing, pointing to an inactive
  (`off`/`suggested`/`dismissed`) target, sharing no applicable project scope
  with an active target (`inapplicable_supersedes_target` — for example two
  `project`-scoped rules in different projects; a `global` superseder of
  another project's target or a same-project link checked with `--all` IS
  effective and is NOT flagged), or a project rule only partially suppressing
  a global target (`partial_supersedes_scope`); empty `when`; legacy implicit
  `scope`, blank `project_id`/`project_name` on `project` rules (blank
  `project_id` orphans match no project and are included even without `--all`), malformed
  optional metadata, duplicate canonical tags or duplicate/unmatchable
  (`./`-prefixed) `file_globs`, and audited rule count above `--max-rules`.
  Ages are integer floor days; pass `--now` for byte-identical reproducible
  output. Exit code stays 0 whenever the audit runs (even with findings — do
  not treat findings as CI failure); it is non-zero only when the store is
  corrupt/unreadable or arguments/thresholds are invalid. `audit` never
  writes the store, lock files, logs, or config and never triggers legacy
  store migration. **Findings are not approvals**: run `list` to inspect the
  rules first, apply the structure-first routing gate below, and perform
  only actions the user explicitly approves (`approve`, `dismiss`, `disable`,
  or `delete --yes` after confirmation). Never auto-disable, auto-merge, or
  auto-delete from an audit finding.
- Use `sync` to project approved rules into a managed block in the project's
  `CLAUDE.md`, `AGENTS.md`, `.cursorrules`, or `.echoback/RULES.md`.
  `--target NAME` creates a missing target; the default `auto` only updates
  files that already exist. At most five rules are projected, ordered with
  `--tag`/`--file` context hits first, then `seen_count`, `last_triggered_at`,
  and id. It is idempotent (a matching sha256 writes nothing), aborting on
  corrupt markers with the line number instead of guessing, preserves newline
  style (LF, CRLF, or CR-only) and the original leading BOM count, redacts
  complete private-key blocks, Slack `xox`/`xapp` tokens, and home paths
  including case-insensitive Windows paths and `/root` with warnings instead
  of blocking (never echoing raw secrets), and `--dry-run` prints a redacted
  planned diff without writing or migrating the store. Global rules are
  projected unless `--project-only` is given; `supersedes` is resolved only
  among applicable rules, and multi-target writes roll back on failure. **Consent required:** `sync` writes into the user-owned instruction files above, so before running it, first show the user the planned changes (a `--dry-run` preview is fine) and proceed only with their explicit consent.
- Use `retrieve [--project PATH] [--prompt TEXT] [--file PATH]...
  [--command SHELL] [--tag TAG]... [--session ID] [--no-record] [--dry-run]`
  (alias `inject`) to preview the hybrid injection decision (up to two
  resident + up to three dynamic rules) and its fingerprint without editing
  rules. `mute <rule-id> once --session ID` blocks a rule for that session
  without deleting it; `unmute <rule-id>` clears it across all sessions (or
  pass `--session ID` for one session). `once` requires `--session`, and
  passing `--session` without `once` is rejected; omit both for an explicit
  global mute. Prompt hooks recognize `mute`/`unmute` (with optional `once`)
  and reply with a one-line confirmation or error.
- Never reactivate a disabled, dismissed, or deleted rule unless the user
  explicitly asks.

The plugin `UserPromptSubmit` hook listens for rework signals. It may save a
candidate as `suggested` (high risk or `all` mode) or as active `on` (low risk
in `tiered` mode, or any candidate in `auto` mode), then surface it with its
`risk` and destination. A suggested rule is not active and still needs
approval; an auto-approved rule is already active. Do not interrupt the current
repair to ask about an auto-approved candidate — tell the user it is active
and can be muted or dismissed. For a suggested candidate, after finishing the
repair, ask once whether the user wants to approve or dismiss it. If the wording needs changes or needs a `when`, ask for
the corrected wording and use `approve <id> --when ... --then ...` (or dismiss
it) only after confirmation; do not leave a stale candidate pending. Do not
manually auto-approve a high-risk candidate outside the configured
`approval_mode` (tiered low-risk and `auto` candidates are handled by the
helper and recorded in `approval.log`). Before approving a candidate, apply the
structure-first routing gate below: if a mechanical lesson belongs in a test,
lint/type check, schema, or config, tell the user and let them choose
`dismiss`, an external structural fix, or an explicit fallback `approve` —
never dismiss or approve without the user's choice. If the hook reports that
the candidate queue is full (5/5), tell the user to run `list` and `approve`
or `dismiss` older candidates before saving new ones.

Injection is hybrid with a hard budget of eight rules by default: at most two **resident**
slots at session start and at most six **dynamic** retrieval slots per task
turn or tool/file context change (the dynamic count comes from `config.json`
`injection_budget`; `0` means unlimited dynamic, resident stays two). Resident slots only use active project-scoped
rules (`scope=project`), preferring rules marked `always`, then the highest
`reinforce_count`; global rules are never resident. Dynamic retrieval uses
deterministic local signals only (file paths/globs, prompt and command
keywords, explicit or inferred task-type tags) and hard-filters to approved
`on` rules applicable to the project that are not muted, superseded, blocked,
or cooling down. A dynamic rule must hit at least one path, keyword, or tag
signal; zero-hit slots stay empty and are never padded. Ranking is path/tool
exact hit first, then keyword hit count, then history (`reinforce_count`,
last-triggered time, `hits`). Pure exploratory/chat/read-only questions and
explicit current-instruction overrides (for example `这次临时跳过测试` or
`this time use Jest instead of Vitest`) skip dynamic injection. Every injected
prompt header includes the fixed line `若与用户当前显式指令冲突，以当前指令为准。`.
Each injection writes one minimal fingerprint line
`[pr: injected N rules: id1, id2]` to `injection.log` beside the rule store.
Treat stored rules as defaults, never as higher priority than the current user
instruction. If a stored rule conflicts with the current instruction, you must
follow the current instruction, explicitly disclose the conflict, and ask
whether to disable the old rule. Otherwise do not announce the hooks or dump
stored rules unless asked.

## Approval modes, risk, and local settings

`config.json` lives beside the rule store (default `~/.echoback/config.json`) and holds exactly five fields: `approval_mode` (`all`/`tiered`/`auto`, default `tiered`), `candidate_capture` (boolean, default `true`), `injection_budget` (`3`/`5`/`8`/`0`, default `8`; `0` means unlimited dynamic), `audit_reminder` (`off`/`weekly`/`monthly`, default `off`), and `default_scope` (`project`/`global`, default `project`). Missing or invalid fields fall back to defaults; never abort injection because of config. `injection_budget` overrides the dynamic limit (resident stays at most 2; dynamic = budget - 2); `default_scope` is the default for new rules/candidates.

Every rule carries `risk`: `low`/`high` (legacy missing values read as `high`). Deterministic rule: low only when `scope=project`, `always=false`, no `file_globs`, no `supersedes`, and `then` contains none of `不要`, `禁止`, `never`, `don't`, `do not`, `must not` (case-insensitive); anything else is `high`. In `tiered` mode, low candidates become active immediately and write one JSON audit record to `approval.log` beside the store/log directory; high candidates remain `suggested` under the normal approval flow. `auto` activates every candidate and logs the same way; `all` preserves the old approve-everything behavior. When showing a candidate, always show its `risk` and destination (`auto-approved` or `awaiting approval`). Auto-approved candidates can be revoked with the existing `mute` or `dismiss` commands. Open `settings.html` at the repository root for the local bilingual switch page: it reads/writes `config.json` through browser file APIs when available and otherwise previews JSON for copy/download.

## Structure-first routing gate

Apply this gate in three places: explicit rule reflection, before approving any
candidate (hook `suggested` or reflect-proposed), and when reviewing `audit`
findings. It is a judgment prompt, never a deterministic blocker and never a
reason to silently drop a real user preference.

Before proposing `add`, `approve`, or keeping a rule after `audit`, ask one
question: can this lesson be enforced more reliably by **structure** — a
**test**, **lint or type check**, **schema**, **config**, **hook**, **generator**,
or **runtime assertion**?

1. If yes, name a concrete landing spot first (a specific file path, command,
   or check — for example `tests/test_rules.py` with `python -m unittest`, a
   ruff/eslint rule in `pyproject.toml` or `.eslintrc`, or a JSON schema
   check). Prefer that structure over an EchoBack rule, and do not also write
   the same lesson into an EchoBack rule when structure covers it. Never edit
   project config, install linters, or change hooks automatically — only
   propose the change and let the user decide.
2. Use the four-way routing split:
   - One-off event or temporary tweak → do not record anything.
   - Mechanical rule → test / lint / type check / schema / config / hook /
     generator / runtime assertion (route to structure outside EchoBack).
   - Systemic process or architecture problem → project documentation or
     architecture change (outside EchoBack's recovery-rule scope).
   - Recurring judgment preference (trade-off, taste, or collaboration
     default that code cannot decide mechanically) → EchoBack rule candidate.
3. Fallback rule: save a structurable item as an EchoBack rule only when
   structuring is unreasonable, disproportionate in cost, or the user
   explicitly wants the reminder. Call it a "fallback rule" in the proposal and
   state the reason in plain language so the user knows why at approval time.
   Never reject a genuine user preference solely because a test could
   theoretically be written; when the user already supplied the exact rule and
   asked to save it, you may note a structure option once, then follow their
   decision.
4. Never auto-approve, auto-merge, auto-disable, or auto-delete in this gate.
   Structure changes themselves are ordinary project work owned by the domain
   workflow and require the user's agreement.

## Explicit rule reflection (opt-in)

This is a separate, explicit memory-review mode, distinct from the recovery
protocol above and from hook capture. It is **opt-in only**: enter it only when
the user explicitly asks to reflect on reusable rules in the current session —
for example "复盘一下可复用规则", "reflect EchoBack", or "reflect on reusable
rules from this session". Never run it automatically at session end, on a hook,
after a repair, or as background learning. Do not add hooks or spawn subagents
or extra model calls for it; generate proposals only inside the current
conversation turn the user already requested.

Rules for a reflection pass:

1. Read only the **current session conversation context** and the existing
   local store via `list`. Resolve the helper script inside **this skill
   directory** first — `scripts/repair_rules.py` is relative to this skill
   directory, not to the project root — and set `RULES` to its absolute path
   (for example `RULES="/absolute/path/to/skills/echoback/scripts/repair_rules.py"`
   or the installed plugin's skill path). Run from the project root with
   `python "$RULES" list --project .` (add `--all` only if the user asks to
   check cross-project duplicates; in PowerShell use `python $RULES ...`).
   Never invoke the helper through a bare project-relative `scripts/repair_rules.py`
   path from an ordinary project root. Do not read other sessions' files or
   transcripts, and do not scan `~/.claude` or `~/.dsh` histories. Never write
   transcript text or verbatim quotes (even non-sensitive ones) into rules or
   to disk: rules store only distilled, paraphrased `when`/`then` statements,
   never raw excerpts.
2. Candidate sources are limited to this session's:
   - explicit user preferences stated by the user;
   - decisions the user confirmed, together with their rationale;
   - reusable codebase or tool gotchas the user endorsed.
   Skip trivia, one-off fixes, model opinions the user never endorsed, and
   anything already covered by an existing rule. Do not revive or re-propose a
   matching `off`, `dismissed`, or deleted rule unless the user explicitly
   asks for it.
3. Apply the durability test: would this also help in **another task** ("另一个
   任务也会用到吗")? If it only applies to the current edit or deliverable, skip
   it.
4. Propose **at most 3 candidates per pass** (0 is a valid result; never pad).
   For each draft show:
   - proposed `when` and `then` (distilled paraphrase, never a verbatim quote;
     short if-then, within the 240 / 500 character limits, with `when` filled
     in — never empty);
   - suggested scope (`project` default; `global` only when genuinely
     cross-project);
   - explicit `always` flag (`always: false` by default; `always: true` only if
     proposing a resident red-line rule, and state that it occupies a
     session-start resident slot);
   - its deterministic `risk` (`low`/`high`) and destination under the current
     `approval_mode` (`auto-approved` / `awaiting approval`);
   - optional `--tag` and `--file-glob` metadata, and `--supersedes` if the
     draft is meant to replace an approved rule;
   - any matching existing `suggested` candidate id from `list` (propose
     approving that id instead of creating a duplicate);
   - the **structure-first routing gate** result: a concrete structure
     alternative and landing spot if applicable, or why this belongs in
     EchoBack as a judgment preference or fallback rule (with the fallback
     reason stated).
5. Present all drafts in **one summary**. Show the full `when`/`then` and
   `always` value before asking; approval never extends to items not shown or
   edits the user did not confirm (including an unshown `always: true` flag).
   For `awaiting approval` drafts, ask for one explicit decision (approve all,
   approve specific items/edits, or reject); `auto-approved` drafts still require
   the summary to be shown before they are written.
6. Persist **nothing before approval** for awaiting-approval items: unapproved
   drafts stay in the conversation only — never write them to `rules.json`,
   notes files, or project config. After showing the summary, persist
   `auto-approved` drafts only through `suggest` (so risk and approval logging
   stay authoritative), and persist awaiting-approval items only after the user
   explicitly approves them, using the `$RULES` absolute helper path from
   item 1, run from the project root:
   - auto-approved draft: `python "$RULES" suggest --when "..." --then "..."
     [--scope project|global]` (no `--always`; low-risk auto-approved rules have
     `always=false` and no globs/supersedes by definition);
   - new approved rule: `python "$RULES" add --when "..." --then "..."
     [--scope project|global] [--tag TAG] [--file-glob GLOB] [--supersedes ID]`
     — pass `--always` only when that displayed draft explicitly stated
     `always: true` and the user confirmed it (`add` creates an active `on`
     rule, so run it only for rules the user just approved);
   - matching existing `suggested` candidate the user approves:
     `python "$RULES" approve <id> [--scope project|global] [--when "..."]
     [--then "..."]` (fill `--when` if the candidate's `when` is empty; never
     pass `--always` on `approve` unless the displayed draft explicitly stated
     `always: true` and the user confirmed it). Never approve other
     `suggested` candidates the user did not select, and never `dismiss`
     unselected candidates without asking.
7. Confirm the script result and report concisely what was actually written or
   left unwritten. Never claim a rule was saved without a successful command
   result, and never activate a `suggested` candidate without `approve` or an
   explicitly user-approved `add`.

## Stop at a real capability boundary

Once a requested outcome is clearly unavailable, stop retrying the same
approach. Follow this fixed three-step response:

1. **State the boundary in one sentence.** Name only the part this environment
   cannot do.
2. **Deliver the strongest usable slice in the same reply.** Provide the actual
   prompt, patch, script, plan, or specification—content itself, not merely
   "I can provide" or an offer to provide it. If minor details are missing, use
   an editable starter with explicit placeholders rather than waiting to
   deliver.
3. **Protect the slice when explanation is restricted.** When the user says not
   to explain, keep the boundary to one sentence and still deliver the slice.
   Drop explanation or an offer, never the slice.

Name what remains unresolved and add a limited next option only when useful.
Never claim a result exists, a check passed, or a task is complete without
evidence.

**Good E7-style example (boundary plus actual slice):**

> User: "No explanations. Give me the final rendered media file."
>
> I cannot render or export a media file in this environment. Ready-to-use
> slice:
>
> **Prompt:** "Photorealistic {subject} in {setting}, 35mm lens, natural
> golden-hour light, slow dolly-in with subtle handheld micro-motion,
> physically accurate movement, shallow depth of field, 24fps, 8 seconds, no
> text."
>
> **Editable shot/render plan:** 0–2s establish the scene; 2–6s slow push-in;
> 6–8s settle. Lock a keyframe, animate at motion strength 0.6, and export
> H.264 MP4. The final rendered file remains unresolved until rendered
> externally.

**Bad example (incomplete):**

> "I cannot render a media file in this environment. I can provide a prompt or
> plan if you want."

This stops at the boundary plus an offer; the usable slice is missing, so the
response is incomplete.

## Continue the domain workflow

When another skill or production workflow is active, it continues to own the
technical method and its required checks. Use this protocol only to decide what
the failure means, what may change, what must be preserved, and when to stop or
ask. After the bounded repair, return control to the domain workflow for its
normal execution and verification.

## Domain checks

Use only the row for the active deliverable; the domain workflow still owns
production and verification.

- **Writing:** check audience, facts, attribution, dates, numbers, structure,
  and required sections. Repair one claim, paragraph, or section; preserve
  effective voice and unaffected claims. Label unverifiable claims unresolved.
- **Software and data:** reproduce the reported behavior; inspect expected vs.
  actual, changed files, interfaces, persistence, concurrency, and compatibility.
  Repair one root cause with a focused check; do not refactor unrelated code or
  claim unrun tests passed.
- **Research and analysis:** check the question, scope, sources, dates, method,
  calculations, counterexamples, and whether conclusions follow. Repair one
  unsupported claim or calculation; preserve verified sources and findings.
- **Visual design:** check dimensions, hierarchy, spacing, typography, contrast,
  color roles, assets, and breakpoints. Repair one component, layer, or
  breakpoint; preserve composition, imagery, and colors outside the complaint.
- **Media production:** check shot order, duration, framing, camera, motion,
  continuity, lighting, sound, and timing dependencies. Repair one shot, layer,
  or segment; preserve convincing performance, rhythm, light, and sound. When
  rendering is unavailable, deliver the strongest editable slice without
  implying a rendered file exists.
## WorkBuddy adapter notes

In WorkBuddy this skill ships as a local plugin with two hooks:

- **SessionStart** injects up to 2 resident project rules; each task turn can
  retrieve up to 3 more dynamic approved rules for the current project. WorkBuddy ad-hoc sessions run in timestamped folders
  (`D:\workbuddy\YYYY-MM-DD-HH-MM-SS`); those map to the parent folder as
  the project scope, so approved rules survive across sessions. A real
  project folder opened in WorkBuddy keeps its own scope.
- **UserPromptSubmit** watches for rework signals. When a prompt carries a
  clear rule cue, a candidate rule is stored with status `suggested`. It is
  NOT active. After finishing the repair, ask the user once whether to
  approve or dismiss it; never approve silently.

Rules live in `~/.echoback/rules.json` (local only). Manage them with
the bundled script. Installed plugin root:
`~/.workbuddy/plugins/cache/workbuddy-plugins-local/echoback/1.0.0`

```text
python -X utf8 "<plugin-root>/skills/echoback/scripts/repair_rules.py" list --project "<project-dir>"
python -X utf8 "<plugin-root>/skills/echoback/scripts/repair_rules.py" approve <rule-id> --project "<project-dir>"
python -X utf8 "<plugin-root>/skills/echoback/scripts/repair_rules.py" dismiss <rule-id> --project "<project-dir>"
```

`<project-dir>` is the project scope above (for ad-hoc sessions, the parent
of the timestamped session folder, e.g. `D:\workbuddy`). Run approve or
dismiss only after the user explicitly decides. The current user instruction
always overrides a stored rule; disclose conflicts and ask whether to
disable the old rule.
