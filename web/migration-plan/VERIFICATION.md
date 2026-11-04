# Verification and handoff

## What this plan verified

The planning pass enumerated and parsed the Python source tree, inspected CLI dispatch/defaults, pipeline orchestration, configuration, output/checkpoint behavior, review session/save implementations, subprocess/playback boundaries, existing test families, both guides, and project instructions. It did not execute real models, benchmark a web application, or prove the existing test suite passes. The source tree has pre-existing staged changes; implementation tasks must preserve them. See [CODEBASE.md](CODEBASE.md) for the inventory snapshot and boundaries.

Only plan documents are deliverables of this change. Validate their local links, unique task IDs, required task sections, dependency existence/order/cycles, master coverage, and coverage of every CLI command. Running all inference or Tk tests is unnecessary to verify a documentation-only change.

## Rules for an implementing model

1. Take one task file and its declared prerequisites. Read the linked architecture/contracts and named source modules before editing. Task paths are implementation targets, not claims that those files already exist.
2. Inspect the current checkout and applicable instructions. Do not reset, stage, commit, or overwrite unrelated user changes. Keep desktop/CLI behavior intact.
3. Implement the stated slice. If the task requires changing a public contract or an unlisted prerequisite, record that conflict and propose a focused prerequisite; do not invent a second framework/queue/schema.
4. Use deterministic synthetic fixtures and fake model/process adapters by default. Do not download models, install drivers, call paid providers, or send user media externally to make tests pass.
5. Deliver code, relevant tests, exact checks/results, and known limitations. Update the task's status and link evidence only after acceptance passes. Do not call skipped GPU, GUI, network-share, or OAuth checks passed.

## Rules for an independent reviewing model

- Re-run each task's acceptance commands/assertions; inspect behavior, not just test names or mock call counts. Include failure and unauthorized paths.
- Check that prerequisites are actually present, public schemas match the contracts, server ownership derives from the principal, and worker inputs cannot choose arbitrary executable/path/config values.
- Use Alice and Bob with deliberately identical filenames, segment IDs, and project names. Attempt cross-user access through list/detail/download/range/events/previews/import references/operation IDs/jobs/cancellation and caches.
- Exercise two real coordinator requests and separate worker processes for concurrency. A unit test with a single in-memory object does not establish distributed safety.
- Fault-inject at every prepare/file-write/manifest/register/head-update boundary. After restart, serve either the old complete revision or the new complete revision; never a mixed successful artifact group. Confirm retained recovery data and pending edits.
- Verify existing regression tests around the changed source domain. Keep test runs bounded to relevant suites until integration milestones. The existing suite uses `unittest`, and several visual tests create a real Tk root; classify these rather than declaring a headless run sufficient.
- Review source/target provenance, speaker IDs, timing origins/ranges, cached clip identity, warning groups, explicit CPU/CUDA intent, prepared speech, and stale-result suppression. Matching the visible text alone is insufficient.

## Test layers

| Layer | Required evidence |
| --- | --- |
| Pure domain | existing/new unittest fixtures; no web framework/model import necessary |
| API/repository | temporary SQLite and private storage, two principals, CSRF/session checks, migration upgrades, input validation |
| Process integration | actual spawned fake CLI helper, stdout flood, child/grandchild termination, EOF, exit codes, event file, retained checkpoints |
| Recovery/concurrency | concurrent claims/edits/retries, expired fence, server restart, partial publish, disconnected browser, storage outage |
| Browser | isolated Alice/Bob contexts, upload/run/download, conflict drafts, keyboard navigation, seeking/preview, failure UI |
| Network mount | two worker hosts with distinct mount roots, delayed visibility, worker partition, interrupted writes, case/rename behavior and restore |
| Real inference | explicit opt-in tiny consented media; CPU baseline and actual GPU host; model/runtime/version record and audio/video inspection |
| Future OIDC | mock issuer endpoints/JWKS, expiry/key rotation, state/nonce/PKCE, issuer/subject mapping, revocation; no live identity provider required in ordinary CI |

Proposed backend smoke command after the test directories exist:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests/web -p "test_*.py"
.\.venv\Scripts\python.exe -m unittest discover -s tests/worker -p "test_*.py"
```

Existing related tests can be selected with `unittest discover -s tests -p "test_<domain>*.py"`. Keep new tests consistent with the repository's conventions; adding pytest is not required. Frontend tasks define and pin their own typecheck/build/browser scripts in `web/client/package.json`, invoked with the package manager selected in the scaffold task.

## Release gates

**A — narration pilot:** two mock users, upload, capability validation, durable pipeline jobs, resource scheduling, cancel/retry/restart, authorized artifacts/ranges/events, quotas, recoverable publication, and browser progress/downloads. Every A task in MASTER must pass; remote-worker protocol contracts exist, but a second physical host is optional at A. Trusted testers only.

**B — speech review:** transcript and SRT corrections, translation assessment/review, terms, pronunciations/numbers, saved speech preparation, browser original/TTS playback, revision conflicts, restart-safe undo and coupled config/SRT saves. No loss of unknown domain fields.

**C — visual parity:** OCR/render modes and all existing major visual operations mapped in CODEBASE; frame families, propagation, similarity previews, geometry, merge/split, re-OCR, display spans, harmonization, authoritative compositing and browser previews. Desktop remains available until parity evidence is recorded.

**D — parallel-server pilot:** actual two-server shared-mount test, worker credentials, mount mapping, queue fairness, network partition/fencing, coordinator outage, stale-worker cleanup, cache isolation and measured shared-drive throughput. Do not open SQLite from a remote worker.

**E — authenticated deployment:** real OIDC adapter, production mock-mode rejection, secure session/CSRF/logout, account linking policy, operational hardening, licenses approved, backup/restore drill, and adversarial tenant tests. Passing A–D with mock login does not satisfy E.

## Evidence record per task

```text
Task ID / source commit or working-tree snapshot:
Changed files:
Commands and exact results:
Acceptance cases (including failures):
Existing regression coverage:
Skipped checks and why:
Manual artifact/UX inspection where applicable:
Known risks / next prerequisite:
Reviewer verdict: pass | changes required | blocked
```

Use an evidence link from MASTER to a small report under `evidence/` when implementation begins. Leave all current tasks `planned`; a written plan is not completed implementation.
