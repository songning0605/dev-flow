---
name: deep-review
description: Atomic Review & PR Delivery node with adjustable depth (R0-R3), automatic escalation on implementation risk signals, legacy diff-hygiene & regression auditing, and automatic Design Doc + Decision Log attachment to PRs.
---

# Deep Review & PR Delivery (Atomic Node)

## Purpose

Make `Review` a first-class, adjustable quality gate equal in importance to `Improve Design`, and ensure every PR carries its Design Doc and Decision Log for human reviewers.

## Step 1: Mandatory Visible `[Handoff Gate]` & Auto-Escalation

**HARD RULE — Before dispatching ANY reviewer**, inspect the signals from `legacy-impl` (or `git diff --name-only <BASE_SHA>..<HEAD_SHA>`) and **print this exact gate line visibly**:

```text
[Handoff Gate] SCOPE_EXPANDED=<true|false> | DESIGN_DEVIATION=<true|false> | NO_CHAR_TEST=<true|false> => Effective Review: R<init> -> R<effective>
```

Escalation rules (non-negotiable):
- If a legacy repo has **no test framework** and existing behavior was modified, `NO_CHAR_TEST` is **`true`** (lack of a test runner is the exact reason deeper review is needed, never an excuse to skip escalation).
- If any 1 flag is `true`: `R0 -> R1`, `R1 -> R2`.
- If 2+ flags are `true`: `R1 -> R2`, `R2 -> R3`.
- Never dispatch an `R1` reviewer when `NO_CHAR_TEST=true`.
- **Verification Freshness Check *(Graded Gate: `R0` exempt; `R >= 1` or `Legacy Mode` mandatory)*:** You **MUST** run `python <plugin-root>/scripts/verify-basis.py check --repo . --design <DESIGN_PATH>` and print `[Verify Check] FRESH | combined=<16-hex> | reviewed=<HEAD_SHA>` (or `STALE` -> re-run verification tests and re-stamp before concluding review). `UNREVIEWED` -> tests are fresh but no reviewer verdict covers this tree yet, which is what Step 2 is for; at `R0` that state is terminal and must not block delivery (Step 3 ① is `R0`-exempt). Emit `[Verify Check] SKIP (no python)` **only** if Python 3 is unavailable.
- `STALE` and `UNREVIEWED` are different gates and neither implies the other: re-running tests and re-stamping **does not** create reviewer coverage — the tree must be stamped with `--reviewed` by a verdict that actually saw it.

## Step 2: Execute Review by Depth (`R0-R3`)

Use `review-checklist.md` in this directory alongside `dev-workflow:requesting-code-review/code-reviewer.md`.

- **R0 (Minimal):**
  - Run full relevant test suite (`dev-workflow:verification-before-completion`).
  - Quick self-check of `git diff --stat` for stray files.
- **R1 (Lightweight Fresh Review):**
  - Dispatch **1 fresh read-only reviewer subagent** over `BASE_SHA..HEAD_SHA` with `DESIGN_PATH` + `review-checklist.md` (focus: Design alignment + Diff hygiene).
  - Fix Critical/Important findings in an initial TDD pass, then clear the `Post-Fix Re-Review Loop` below; defer Minors to report.
- **R2 (Standard Legacy Review):**
  - Dispatch **1 thorough fresh read-only reviewer subagent** over `BASE_SHA..HEAD_SHA` with `DESIGN_PATH`, `Ruling:` list, and the full `review-checklist.md` (Design alignment + Diff hygiene + Legacy compatibility/dirty data + Characterization test coverage).
  - Fix Critical/Important findings with failing-test-first proof; re-verify full suite, then re-dispatch per the `Post-Fix Re-Review Loop` below.
- **R3 (Deep Multi-Lens Review):**
  - Per-task reviews were already run if `subagent-driven-development` was used.
  - Dispatch **3 parallel fresh read-only whole-branch reviewers** in one turn over `BASE_SHA..HEAD_SHA` using the exact role templates in `review-lenses.md`:
    1. **Lens A — Design & Decision Compliance:** Verifies implementation matches `DESIGN_PATH` and every `Decision Log` / `Ruling:` entry.
    2. **Lens B — Legacy Regression & Diff Hygiene:** Audits diff scope lock, unintended edits to legacy code, backward compatibility, dirty/null data, and characterization tests.
    3. **Lens C — Concurrency, Security & Rollback Readiness:** Audits race conditions, error paths, security boundaries, migrations, and whether rollback actually works.
  - Main agent synthesizes all 3 reports, deduplicates, fixes Critical/Important findings with TDD proof, runs a scoped verification pass, then drives the `Post-Fix Re-Review Loop` below to convergence.

### Findings Ledger (mandatory for `R1+`: reviewers' output is NOT the verdict)

Collapse every returned finding into one printed table before stating any conclusion:

| Finding (`file:line`) | Lens / Source | Disposition | Why |
| :--- | :--- | :--- | :--- |
| ... | A / B / C / 专项 | Fixed / Escalated-to-user / Deferred / Rejected | ... |

Hard rules on the synthesis (they override in-the-moment judgement):
- Every finding from **any** lens that is not an explicit cosmetic `Minor` must appear in the ledger with an explicit disposition — whatever that lens labelled it: `Critical` / `Must Fix` / `Important` / `Should Fix` / `Bug` / `Risk` / `Concern` / `Declined to Judge` / `待验证`. The label taxonomy belongs to the reviewer, not to the synthesizer; re-labelling a `Risk` as "not a finding" is the same failure as dropping it. Silently dropping, deferring, or reclassifying a returned finding is a review failure — never a simplification.
- **An unresolved `Critical`/`Must Fix` blocks the words "passed / Ready / 终审通过".** Report `With Fixes pending: N`, never completion while a Must-Fix is open.
- **Defer criterion for pre-existing defects:** "pre-existing / out of scope" is valid **only if** this branch does not change the defect's visibility or consequence. If the new feature turns a silent defect into user-visible wrong state (red validation error, hidden value, wrong default), it is **Must-Fix this round**.
- A report line contradicting a reviewer's finding (e.g. claiming "identical behavior/params" while a lens reported a difference) is an **claim falsification**: restate the finding, never overwrite it.

*(If the harness has no subagent tool, execute the active lens checklist sequentially as a dedicated read-only self-review pass and explicitly disclose "self-review fallback" in the final report.)*

### Post-Fix Re-Review Loop (Bounded, `R1+`)

A ledger disposition of `Fixed` is a claim, not a verdict — a fix nobody re-read is an unreviewed change. Every fix wave after a verdict runs this loop:

1. **Fix + verify.** **You** (the review owner — at whole-branch level there is no implementer subagent to resume) fix Critical/Important findings with failing-test-first proof, commit, re-run the tests covering the amended code, then re-stamp verification (`verify-basis.py stamp --repo . --design <DESIGN_PATH> --cmd "<VERIFY_CMD>"`, **without** `--reviewed`). `check` then correctly reports `UNREVIEWED` (`reasons=code_changed_since_review` if a `--reviewed` seal already existed, otherwise `no_review_stamp`) — that is the state this loop exists to clear, never a successful review.
2. **Scoped fresh re-review.** Dispatch **one fresh read-only reviewer** scoped to the fix diff only, where `FIX_BASE` is the tree the previous verdict saw (`git diff -U10 FIX_BASE..HEAD > fix-round-<N>.diff` plus `git log --oneline FIX_BASE..HEAD` for the commit list, or `bash <plugin-root>/skills/subagent-driven-development/scripts/review-package PLAN_FILE FIX_BASE HEAD` by its absolute path from the working tree you are executing in, when an sdd plan file exists). Hand it the still-open findings verbatim **and the `Ruling:` list**, plus `DESIGN_PATH` and the fix report (covering tests named, command run, output); template: `subagent-driven-development/re-review-prompt.md`. It verdicts each open finding `ADDRESSED` / `NOT ADDRESSED` — a finding already ruled on counts as addressed-by-ruling and leaves the list — and flags new breakage **only inside that diff**. Exception: when the Change Lock requires a full `R` pass (shared / cross-repo / public contract), that whole-branch pass over `BASE_SHA..HEAD` replaces the scoped re-review for this round.
3. **Adjudicate the round.** New Critical/Important introduced by the fix diff joins the open list; findings carrying a recorded `Ruling:` leave it. Out-of-scope observations are ledgered as deferred Minors and never extend the loop. Append one line to the delivery report / progress ledger: `Review round <N>/5 (<X> addressed, <Y> open — <one-liners>; commits <a7>..<b7>)`.
4. **Converge or cap.** Exit when a round returns zero open Critical/Important. **Maximum 5 rounds.** At round 5, stop dispatching and adjudicate each open finding yourself: contestable, or real-but-deferred → `parked — Ruling: <why the code stands>`; real and load-bearing (shared component, public contract, auth/security, user-visible state) → **escalate to your human partner** and report `With Fixes pending: N`. Adjudicating before the cap to end a loop is pre-judging with a different name. A post-verdict round (a user bug arriving after the seal) starts a fresh 5-round budget.

The loop never substitutes for the active `R`-level pass: except for step 2's full-`R` exception, the re-reviewer sees only the fix diff. Seal with `stamp --reviewed` (Step 3) **after** the loop converges — a `--reviewed` stamp written earlier covers a tree the reviewers never saw.

*(No subagent tool: run the scoped re-review checklist yourself as a dedicated read-only pass, disclose "self-review fallback", and mark those dispositions `Fixed (self-verified)`. The 5-round cap and the breaker still apply.)*

## Step 3: Seal, Report, Finish Branch

These three things run in causal order — the seal records the tree, the report reads the seal, the handoff delivers both. Any other order yields a delivery report that can only say `UNREVIEWED`, which is why the seal comes first.

**① Review Stamp *(Graded Gate: `R0` exempt; `R >= 1` mandatory)*:** record that reviewer(s) actually saw this tree — the tree they were dispatched against, not the one you verified afterwards:
```bash
python <plugin-root>/scripts/verify-basis.py stamp --repo . --design <DESIGN_PATH> --cmd "<VERIFY_CMD>" --reviewed
```
and print `[Review Stamp] reviewed=<HEAD_SHA> | verify=FRESH` (emit `[Review Stamp] SKIP (no python)` only if Python 3 is unavailable). `check` afterwards must be `FRESH`; if it reports `UNREVIEWED`, the conclusion no longer covers the tree. At `R0` no reviewer verdict exists: write no seal, and treat `UNREVIEWED` as that level's terminal state — never fabricate a seal to make a gate go green.

**② Delivery Report & Scope Audit *(Graded Gate: `R0` exempt; `R >= 1` or `Legacy Mode` mandatory)*:** run this **after** ①, so the receipt describes the sealed tree:
```bash
python <plugin-root>/scripts/gen-report.py --repo . --base <BASE_SHA> --head <HEAD_SHA> --depth "D<x> / R<y>" --design <DESIGN_PATH>
```
and print one visible receipt line: `[Report Gate] changed=<N> | out_of_scope=<M> | noise_excluded=<K> | verify=<FRESH|STALE> | review=<REVIEWED|UNREVIEWED>` (emit `[Report Gate] SKIP (no python)` **only** if Python 3 is unavailable). A report generated before the seal reads `UNREVIEWED` by construction — that is an ordering artifact, not a finding about the diff.

**③ Finish branch:** hand off to `dev-workflow:finishing-a-development-branch` to verify tests, present the integration menu (Merge locally / Push & Create PR / Keep branch), and handle cleanup. **Never hand off before ① and ②**: Option 1 merges and deletes the feature branch (nothing left to seal afterwards), and Option 2's PR body is where the report has to already exist.

If the handoff rewrites the branch after the seal — rebase, squash, or merging onto a moved base — the recorded `code_hash` no longer matches the delivered tree: re-seal it, and re-run the `Post-Fix Re-Review Loop` if the content actually changed (Post-Review Change Lock below).

**Mandatory PR Enhancement (Option 2: Push and Create PR):**
When creating the PR, always include a `## Design & Key Decisions` section in the PR body (merging cleanly with the repo's `.github/PULL_REQUEST_TEMPLATE.md` if present):

```markdown
## Design & Key Decisions
- **Design Doc:** [<filename>](<relative-path-in-repo-or-external-url>)
- **Workflow Depth:** Design `D<x>` | Review `R<y>`
- **Key Decisions:**
  - <Top 3-5 bullets distilled from the Design Doc's Decision Log & Impl Rulings>
- **Blast Radius & Rollback:** <1-2 lines from Design Doc>
```

Verify every commit or the PR body clearly links the design so reviewers never have to reverse-engineer intent from raw diffs.

**Post-Review Change Lock:** a verdict covers exactly the tree it was dispatched against. Any code change after that verdict (hotfix, review follow-up, amend) **invalidates the review**, not merely the verification stamp — re-dispatch reviewers scaled to the blast radius (shared / cross-repo / public contract => full `R` level, never "trivial") as one round of the `Post-Fix Re-Review Loop` above, before re-stamping. A user-reported bug arriving after the verdict is a **new review round**, never a "trivial fix" (it is exactly how an unreviewed shared-component edit ships).

## Step 4: Log Bounded Workflow Metric (Plan B Evolution Input)

After review and PR preparation finish, append **one** compact whitelisted metric line (<= 500 bytes, no code or diffs) to `~/.agent-plugins/dev-workflow-metrics.jsonl` using the plugin's `scripts/log-metric.py`:

```bash
python <plugin-root>/scripts/log-metric.py log \
  --repo-mode <legacy|greenfield> \
  --init-d <D0-D3> --final-d <D0-D3> \
  --init-r <R0-R3> --final-r <R0-R3> \
  --escalations "<comma-separated flags or empty>" \
  --hit-perspectives "<comma-separated perspective IDs that produced Must-Fix/Trade-Off>" \
  --ruling-count <N> \
  --friction-tags "<0-3 short tags, <=32 chars each>"
```

Skip silently if the user opted out of metrics or if Python is unavailable. Never write business code, file paths, or raw user text into `friction-tags`.
