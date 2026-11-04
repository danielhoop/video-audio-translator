# Web architecture

Status: proposed implementation design, 2026-11-04. This document plans a migration; it does not claim that a web server exists yet. Read [the master task list](MASTER.md), [codebase analysis](CODEBASE.md), [contracts](CONTRACTS.md), and [verification guide](VERIFICATION.md) together.

## Decisions

1. Keep Python, the installed CLI, backend adapters, native decoding/rendering, and versioned domain JSON as the processing system. Do not rewrite inference or timeline logic in JavaScript.
2. Add a thin Python FastAPI coordinator, a TypeScript/React browser client, and a separate Python worker service. Serve the client and API on one origin. React is a UI choice, not a reason to introduce another application server or server-side rendering.
3. Store media, transcripts, visual documents, terminology, pronunciation maps, reports, checkpoints, and clips beneath each user's server-side directory. SQLite stores identities, ownership, artifact manifests/revisions, sessions, job scheduling, events, and operation status. It does not become a second transcript store.
4. Start with one coordinator and one worker. Support additional workers on different servers using a shared mounted drive and an internal coordinator API. **Keep SQLite on the coordinator's local disk. Remote workers never open its database file.**
5. Introduce authentication through a replaceable principal provider. Development uses explicitly enabled mock sessions; future login uses an OpenID Connect provider with OAuth authorization code + PKCE. Ownership always uses an internal UUID, never an email, provider subject alone, or browser-supplied owner field.
6. Treat the desktop and CLI as supported clients during migration. Ship review capabilities incrementally; do not claim parity after only implementing `run` in a browser.
7. No user file sharing, organization roles, live collaborative text merging, billing, model marketplace, or arbitrary plugin execution in the first release. Two tabs belonging to one user still require safe conflict handling.

## Components and boundaries

```mermaid
flowchart LR
  B[Browser] -->|same-origin HTTPS; session cookie| C[FastAPI coordinator]
  C --> D[(SQLite on local disk)]
  C --> F[Shared drive: private user directories]
  W1[Worker on server A] -->|authenticated internal API| C
  W2[Worker on server B] -->|authenticated internal API| C
  W1 --> F
  W2 --> F
  W1 --> P1[CLI child processes]
  W2 --> P2[CLI child processes]
  P1 --> M1[Local read-only model cache]
  P2 --> M2[Local read-only model cache]
```

The coordinator authenticates, authorizes, validates, schedules, and publishes. It imports only lightweight application modules and headless review services. It never loads an inference model during HTTP requests. Heavy previews and review translations also use scheduled workers.

Workers execute typed, versioned job specifications. They do not accept arbitrary command lines. Build argv as a list for `sys.executable -m video_audio_translator`; never use a shell. Reuse `cli.py`, `pipeline.py`, config/default validators, and adapters. Extract UI-bound domain logic only where necessary. Model setup is an operator action, outside a user's job.

Initial proposed source layout:

```text
src/video_audio_translator/review/  # shared headless domain logic used by CLI/desktop and web
web/src/video_audio_translator_web/
  # API, coordinator, worker and AWS integration; separate Python package
web/pyproject.toml     # web package and dependencies; depends on the installed CLI distribution
web/client/            # TypeScript React client and browser tests
tests/web/             # API, isolation, storage, jobs, review integration tests
tests/worker/          # process, lease, recovery, remote-worker tests
web/migration-plan/    # this plan only
```

Keep the web application in its own Python distribution configured by `web/pyproject.toml`, with package `video_audio_translator_web` under `web/src`. It depends on the installed CLI distribution; the CLI has no dependency on the web package. Install both packages in worker images, and the web package plus the CLI where shared headless services are required. Existing CLI imports must work without FastAPI/React tooling. Pin tested dependency sets when implementing; no dependency versions are asserted by this plan.

## Storage, ownership, and portable paths

```text
<coordinator-local-state>/metadata.sqlite3
<shared-data-root>/
  users/<internal-user-uuid>/
    projects/<project-uuid>/
      uploads/<asset-uuid>/<safe-original-name>
      documents/<document-uuid>/revisions/<revision-uuid>/...
      language-config/revisions/<revision-uuid>/movie.language-config.json
      jobs/<job-uuid>/attempts/<attempt-uuid>/
        workspace/       # owned writable copies + effective config
        outputs/         # attempt-private outputs and complete stage manifests
        logs/            # private stdout/stderr and structured event journal
        recovery/        # retained journals; stable within this attempt
      caches/            # private content-addressed complete clip/preview cache
      exports/           # explicit export bundles, subject to retention
```

These are managed web paths. CLI naming helpers still select filenames within the assigned workspace. Do not change desktop default layouts, relocate existing user media, or rename existing artifacts as a side effect of adding the web service. Application/model configuration and model caches live outside user-writable storage.

An artifact has a logical ID and a validated root-relative storage key using `/` separators. Each server maps that key to its own mount root, such as `Z:\vat-data` or `/mnt/vat-data`. Do not persist one machine's absolute mount path as the distributed identity. A worker materializes a private CLI workspace and explicitly resolves the known path-bearing JSON/config fields for that machine. Rebase media, review images, language-config, and dependent artifact references through an explicit manifest, including nested source ancestry. Preserve original path provenance separately. Unknown absolute path fields remain inert metadata; never follow them. Test Windows-to-Linux and Linux-to-Windows fixtures.

The artifact API accepts IDs, not filesystem paths. Original filenames are display/download metadata. Reject traversal, absolute/drive/UNC paths, alternate data streams, reserved Windows names, symlinks/reparse-point escapes, and JSON references outside the authorized manifest. Inspect nested config and document fields, not just upload names. Never mount the whole data root as public static content. APIs authorize thumbnails, media ranges, backups, logs, exports, and event streams exactly as they authorize JSON.

Shared models may be cached locally per worker or mounted read-only with operator-controlled versioning. User media, clips, provider responses, translations, and caches stay private; no cross-user cache deduplication in the first release. Native worker processes are trusted application infrastructure, not a security boundary against a compromised worker. For untrusted tenants, harden worker execution using per-job filesystem views/OS isolation; a shared service account with access to every directory cannot enforce filesystem secrecy against arbitrary native code.

## Metadata and identity

Use one SQLite database with foreign keys, migrations, short transactions, bounded busy retries, and indexes beginning with owner/project for user-facing lookups. WAL is appropriate on the coordinator's local disk. Database access remains behind repositories so PostgreSQL can replace it if multiple active coordinators or sustained write contention become necessary.

Minimum entities are specified in [CONTRACTS.md](CONTRACTS.md). Internal users are stable across authentication changes. Future external identities use the unique pair `(issuer, subject)` linked to the internal user. Email is mutable display data, not an identity key. Mock identities have a distinct issuer namespace; never automatically link a real OAuth account by matching email. Provide an explicit administrative linking/import procedure later.

Development mock mode provisions at least Alice and Bob for isolation tests. A server-side selected user or an explicitly development-only session selector creates the same opaque session cookie used by the browser. Do not trust `X-User-ID` on normal routes. Production startup fails if mock authentication is enabled. Until real authentication is implemented, expose the service only in a trusted development environment; a mock selector offers no protection from another tester.

Browser sessions use HttpOnly cookies, SameSite policy, TLS in deployed environments, expiry/revocation, CSRF protection on mutations, and Origin validation. Restrict CORS to the application origin. Keep provider and worker credentials out of browser storage and job logs. Worker identities are separate from end-user sessions and are restricted to assigned attempts/internal endpoints.

## Durable jobs and parallel servers

All long operations return `202` and a job ID. Closing a browser never cancels processing. A job records an immutable, versioned request with source revision IDs/hashes, effective configuration, backend/model identities, resource class, code/runtime version, owner, and idempotency key. The submitted request and effective request are distinct for audit; retry does not silently pick up changed defaults.

Initial resource classes: GPU-exclusive per physical GPU, bounded CPU-heavy, lightweight I/O, and interactive preview/review. Explicit CPU/CUDA intent remains intact; never silently move CUDA requests to CPU. On the current 4 GB RTX 3050, allow one GPU-heavy job at a time. Bound OCR/render/translation threads together with host-level concurrency to prevent multiplicative oversubscription. Use per-user queue limits and round-robin admission with bounded interactive priority to prevent starvation.

The coordinator owns job state. A worker registers capabilities, polls/claims through authenticated HTTP, heartbeats, appends sequenced events, and submits a candidate output manifest. A SQLite transaction atomically chooses the claim and assigns an attempt ID, lease expiry, and increasing fencing token. A worker's local supervisor enforces its own GPU slot even when disconnected. Stop new scheduling on a worker with stale health. A replacement attempt may run on another server, but cannot overlap the same local GPU slot through a stale claim.

Lease expiry does **not** prove a child stopped. An expired worker can only write its unique attempt directory. It cannot publish document heads or final artifact registry entries. The coordinator rejects callbacks and publications with an old fencing token. On reconnect the worker kills its orphan child tree before accepting another claim. Cancellation and deletion similarly revoke publish authority before cleanup. Never let workers directly update a shared mutable head JSON.

Workers may safely duplicate computation after a partition. Guarantee at-most-once accepted publication for a revision, not exactly-once inference or provider charges. Paid/provider jobs require explicit retry policy and cost reservation; do not automatically retry an uncertain external call. Preserve the current assessment retry semantics separately from infrastructure retry semantics.

`run` remains an internal CLI pipeline, not a browser-orchestrated chain of separate HTTP calls. Add structured CLI lifecycle events and complete-stage manifests so earlier successful stages can be registered after later failure. Native `result_json` and detected-language filenames remain authoritative. Do not infer completion from a printed progress percentage, guessed path, or mere existence of a partially written file.

## Publication and concurrent editing

Existing publishers replace each file atomically, but JSON/SRT and media/report pairs are not atomic sets. Web visibility needs a higher-level manifest boundary without changing that CLI promise.

1. Capture source revision(s) and project-language-config revision at submission. Materialize private writable copies. Processing never mutates the active document head.
2. Produce output in a unique attempt workspace. Preserve complete checkpoints/clips after failure. Flush/close outputs and calculate a manifest with hashes, sizes, types, relationships, and complete-stage status.
3. Coordinator validates ownership, lease/fence, file containment, schema, and manifest bytes through its mount. Before final hashes are recorded, rebase known path-bearing fields to validated project-relative references described by the artifact manifest. Worker-local absolute paths remain scratch/provenance only; the next worker resolves these logical bindings explicitly. Copy into a new revision directory owned by the coordinator when worker-writable attempt data cannot be made immutable. Validate the copied bytes, then write a completion manifest last. Do not expose files that are still being written.
4. In one short SQLite transaction, register the complete artifact group and advance the logical document head only if the expected input/head revision still matches. A completed translation from an older source may be retained as a historical result, but must not become the current head without explicit user action.
5. Recovery reconciles filesystem completion manifests and DB operation records after crashes. Unregistered completed candidates are quarantined/recoverable, not silently promoted. DB entries whose manifest/bytes are missing are unavailable, never successful downloads.

Remote filesystems have differing rename, locking, durability, visibility, and cache behavior. Test the actual mount implementation. Do not base correctness on Python thread locks or an assumed cross-host `os.replace` transaction. Completion markers plus immutable versions and coordinator-only head publication are mandatory. If coordinator reads cannot yet see matching hashes, delay publication or fail recoverably. Shared-drive outage makes affected storage operations unavailable; it does not mark data absent and trigger replacement.

Review commands include operation ID and expected document/config revisions (`If-Match` for the primary resource). Missing preconditions return `428`; stale ones return `409` with current revision and conflict details. A successful command commits one immutable revision and structured change summary; an async command returns a durable operation/job ID. Retries of the same operation ID return its prior outcome. Two tabs cannot silently overwrite one another.

Serialize mutation preparation per project for the first implementation, with short coordinator transactions and per-project operation ordering. Long inference runs outside a database transaction on an input snapshot. Recheck revision/content/request-ID before merging results. Source edits retain old target text with `translation_outdated`; stale translations never replace newer drafts. Preserve frame propagation, derived-length recalculation, explicit review decisions, and grouped undo semantics.

For coupled JSON/SRT/language-config edits, prepare a revision set and update all DB head pointers in one transaction after all files validate. Store an operation journal for recovery. Existing desktop saves remain individually atomic; do not assert that an old `ReviewSaveQueue` or content fingerprint alone is a distributed lock. Web edits do not save directly into files open in a desktop editor. Import/export creates a deliberate synchronization boundary.

Undo is a new compensating operation on the current revision, referencing the original operation. Reject if later conflicting edits prevent safe reversal. A global in-memory undo stack is insufficient after restart or with multiple tabs. Browser drafts are distinct from committed revisions; show saving, saved, failed, and conflict states truthfully.

## Configuration, setup, and external backends

Reuse `config.json`, `cli_defaults.py`, `RUN_DEFAULT_SOURCES`, capabilities, and backend option validation. The source currently has layered `--global-config`, `--project-config`, and `--config-precedence`; do not implement from the older abbreviated AGENTS descriptions alone. Capture actual effective precedence and explicit-option provenance.

Operator-only settings include adapter import paths/scripts, executable/runtime/model/font/dictionary locations, download URLs, package requirements, native parameter mappings, environment variables, setup consent, provider credentials, and global defaults. Users select approved model/backend IDs and safe typed options, language pairs, voices, timings, and review thresholds. An imported movie config is data to validate and filter, never permission to load code or download a URL.

Web jobs always disable interactive stdin, error pauses, automatic pip installation, automatic model/runtime/font/dictionary downloads, and desktop GUIs. Explicitly supply a safe policy so layered defaults cannot re-enable them. Missing setup produces a structured `setup_required` error for an operator. Reuse CLI setup commands manually in a maintenance environment, then advertise healthy capabilities per worker. No automatic driver installation.

Codex translation and assessment currently launch processes using host authentication. Disable these in multi-user deployment by default. Enabling one requires an operator-approved service credential policy, allowed model options, data-disclosure consent, timeout/cost limits, and isolation from the coordinator's personal home/config. Do not execute uploaded assessment adapters or expose `adapter-directory`. Local-model mode stays offline after provisioning.

## Browser scope and media

The browser handles forms, tables, selection, drafts, canvas gestures, playback controls, and accessible feedback. Python retains OCR, dictionary coverage, translation, pronunciation, numeric normalization, synthesis, geometry/family/merge decisions, authoritative preview compositing, and export rendering. Canvas overlays may give immediate interaction feedback, but the server validates coordinates and generates authoritative final-text previews.

Original media uses authenticated byte-range delivery. MP4 containers do not guarantee browser-compatible codecs; generate a bounded, cached playback proxy when needed. Preserve the original, selected audio stream, source/range time origins, rotation/display dimensions, and seek offsets. Convert SRT to a derived WebVTT response for browser captions; canonical SRT stays available. Source and TTS audio play in the user's browser, never through server `sounddevice`. Preview results carry input revision/request IDs and stale responses are discarded.

Paginate/filter large transcript and visual inventories on the server and virtualize browser rows. Return DTOs with artifact URLs rather than raw filesystem paths. Bound thumbnails, decoding, regex inputs, image dimensions, multi-range requests, log retention, and request sizes. Disconnecting an event stream must not backpressure or block a worker. Server-Sent Events with replay IDs and polling fallback suffice; WebSockets are unnecessary initially.

## Delivery and scaling

Release A: mock multi-user foundation plus upload, narration pipeline, job monitoring, and downloads. Release B: speech/transcript/terminology/pronunciation review. Release C: OCR processing and complete visual editing parity. Release D: remote worker deployment and shared-drive failure validation; the protocol and storage keys are designed before A. Release E: real OIDC before untrusted/public access. A test deployment can complete D before C if compute capacity is needed earlier.

One active coordinator is an explicit availability limitation. A shared drive allows compute parallelism but does not make SQLite or the coordinator highly available. Back up DB and artifact manifests consistently; prepare a tested restore/failover procedure. Move to PostgreSQL and a durable external queue only when multiple active coordinators, remote DB access, or measured queue/write load requires it. Shared-drive bandwidth, GPU memory, licensing, and decode/render CPU can become bottlenecks before SQLite does.

Retain existing JSON schemas and cache identities. Add web manifests and metadata beside them. Do not invent a domain schema migration or invalidate all cached clips merely to add ownership. Record schema/job-protocol versions so queued jobs can be rejected or drained across incompatible deployments.

## Sources for infrastructure constraints

- SQLite documents that WAL databases require processes on the same host and that writes serialize: [WAL](https://www.sqlite.org/wal.html), [SQLite over a network](https://www.sqlite.org/useovernet.html). This is why the shared mount carries artifacts but not a remotely opened SQLite database.
- FastAPI distinguishes heavy work from request background tasks and documents memory duplication across processes: [background tasks](https://fastapi.tiangolo.com/tutorial/background-tasks/), [deployment concepts](https://fastapi.tiangolo.com/deployment/concepts/). Separate CLI workers are the design choice here; Celery is not required for the first coordinator.
- Starlette supports range responses: [responses](https://starlette.dev/responses/). Authorization and application-level range limits still need implementation and tests.
- Future OAuth flow design follows [RFC 9700](https://www.rfc-editor.org/info/rfc9700/). Use OIDC for identity; OAuth alone is not a user identity protocol.

## AWS extension

The separate [AWS migration master](aws/AWS-MASTER.md) covers elastic CPU/GPU workers, private object storage, PostgreSQL metadata and usage billing. It extends the local/shared-drive profile; cloud/billing choices previously deferred here are addressed there. All AWS task IDs use the `a` prefix.
