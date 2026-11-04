# Contracts to implement

These contracts are requirements for the tasks, not a claim of existing endpoints. Keep domain JSON schema 1.0 unchanged. Generate API schemas and typed browser clients from one validated API definition.

## Identity and database

All UUIDs are opaque, server-generated identifiers. All times use UTC. User IDs cannot be changed through resource payloads. Every owner relationship is checked at both lookup and mutation boundaries; child ownership must agree with its parent. Foreign IDs return the same `404` shape as nonexistent IDs.

| Entity | Minimum fields and constraints |
| --- | --- |
| users | id, display_name, status, created_at; no provider-dependent path names |
| external_identities | user_id, issuer, subject; unique(issuer, subject); mock issuer distinct |
| sessions | hashed opaque token, user_id, expiry, revoked_at, CSRF binding; raw token never logged |
| projects | id, owner_user_id, display_name, status, created_at, deletion_requested_at |
| assets | id, project_id, owner_user_id, storage_key, original_name, byte_size, hash, media metadata, ready state |
| documents | id, project_id, owner_user_id, kind, head_revision_id |
| revisions | id, document_id, parent_revision_id, content_hash, manifest_key, operation_id, created_at; immutable |
| artifact_groups / artifacts | group ID, owner/project, producing job/attempt, role, storage key, size/hash/MIME, input revisions, complete/unavailable state |
| jobs | id, owner/project, kind, protocol_version, submitted_spec, effective_spec, expected_heads, state, idempotency_key, request_hash, cancellation_requested_at |
| attempts | id, job_id, worker_id, fence, lease_expiry, heartbeat_at, state, workspace_key, exit_code, error_code; unique(job_id, fence) |
| workers | id, credential hash/reference, approved capabilities, mount readiness, heartbeat, health, host resource slots |
| events | job_id, monotonic sequence, attempt_id, event type, payload, created_at; unique(job_id, sequence) |
| operations | id, owner/project, type, expected revisions, request hash, state, candidate manifest, committed revisions, error; unique(owner, project, id) |
| quota_reservations | owner/project/job, reserved bytes/compute/provider cost, state and expiry; reconcile on recovery |
| audit | actor kind/id, owner/project/resource IDs, action, operation/job, outcome, timestamp; no raw transcripts or secrets by default |
| preferences | user_id, project/document scope, versioned UI preferences; no Tk window objects/geometry contract |

SQLite is metadata authority. JSON bytes are content authority. Do not copy full segment/track arrays into database rows as a parallel authoritative representation. Disposable search indexes may be added later, with a documented rebuild path.

## API surface

Version routes under `/api/v1`. All routes except health/development-login and the eventual OIDC entry points require a principal. Health exposes no local paths, credentials, or document names. Internal worker routes use separate credentials and do not accept browser cookies as authority.

| Route family | Behavior |
| --- | --- |
| `GET /me`, `POST /logout` | current internal identity and session revocation |
| `POST /dev/session` | explicitly enabled development-only choice among provisioned mock users; same CSRF/origin rules |
| `/projects` | owner-scoped create/list/detail/rename/delete request |
| `/projects/{id}/uploads` | create reservation, stream bounded upload, finalize validation; unfinished files are not assets |
| `/projects/{id}/imports` | validated JSON/SRT/movie-config + explicit asset bindings; no inferred server paths |
| `GET /capabilities` | approved commands/backends/languages/options/voices and eligible worker health; no arbitrary adapter code |
| `/projects/{id}/jobs` | typed job submit/list; server supplies owner and paths; `202` with durable ID |
| `/jobs/{id}`, `/jobs/{id}/cancel`, `/jobs/{id}/retry` | authorized state, idempotent cancellation, explicit new attempt policy |
| `/jobs/{id}/events?after=...` | authenticated SSE with `Last-Event-ID`, bounded replay, explicit history-expired reset; polling equivalent |
| `/artifacts/{id}/content` | authorized download/range/conditional response; never a path argument |
| `/documents/{id}` | metadata, head revision, ETag and provenance summary |
| `/documents/{id}/segments`, `/documents/{id}/tracks`, `/documents/{id}/frames` | bounded deterministic filtered pages tied to a revision |
| `/documents/{id}/operations` | discriminated typed domain command, operation ID, expected revisions; no unrestricted JSON Patch |
| `/operations/{id}` | durable save/translation/OCR outcome and committed revision IDs |
| `/documents/{id}/previews` | bounded audio/frame/video proxy job; authorized result artifacts |
| `/projects/{id}/language-config` | approved vocabulary, terminology, pronunciation data only; CAS revisions |
| `/internal/v1/workers/...` | registration/health, claim, heartbeat, events, completion/failure; attempt-scoped authorization |

Use `400` for malformed syntax, `401` for no valid session, `403` for an authenticated prohibited global action, `404` for unknown/foreign resources, `409` for revision/idempotency/state conflicts, `413` for body limits, `422` for typed/domain validation, `428` for missing edit preconditions, `429` for quotas/admission, and `503` for unavailable storage/setup/capacity service. A durable CUDA job may queue with no free slot; do not confuse busy capacity with unsupported capability.

Error envelope: `{error: {code, message, request_id, details}}`. Details use logical resource IDs, field errors, and supported remediation, never secrets, other users' names, or absolute host paths. Raw diagnostics remain private/operator-controlled.

## Job submission and events

Illustrative request (IDs abbreviated only in this example):

```json
{
  "kind": "run",
  "protocol_version": 1,
  "input_asset_id": "asset-uuid",
  "input_revision_ids": [],
  "options": {
    "source_language": "auto",
    "target_language": "en",
    "transcription_device": "cuda",
    "translation_device": "cpu",
    "synthesis_device": "cuda",
    "skip": []
  },
  "replace": false
}
```

`Idempotency-Key` is scoped to principal/project/operation. Same key + same normalized request returns the original resource. Same key + different request returns `409`, including concurrent submissions. Do not include server-generated timestamps in the request identity. Publish a documented retention horizon for keys; never silently duplicate an operation within it.

State transitions:

```text
queued -> running -> succeeded | failed | interrupted
queued -> cancelled
running -> cancelling -> cancelled | failed
running -> publishing -> succeeded | failed
```

Cancellation and publication compete through one coordinator transaction. If completion committed first, cancel returns the terminal state. If cancellation committed first, reject publication. `publishing` cannot be claimed as a new execution. Lease loss marks the attempt interrupted; explicit retry creates a new fenced attempt under the same immutable job request, or a new job if inputs/options change. No automatic uncertain paid-call retry. A failed pipeline may have complete stage artifact groups; distinguish these from the overall result.

CLI machine events are versioned JSONL on a dedicated file/channel, separate from human stdout/stderr and the existing `VAT_INPUT` protocol. Event types include `stage_started`, `progress`, `warning`, `stage_completed`, `artifact_group_ready`, `stage_failed`. Include stage/unit/total/percent where known, input revision, effective output filenames, and complete manifest references. Unknown progress stays indeterminate; only successful manifest validation means completion. Coordinator events add authoritative job/attempt/sequence/fence. Reject wrong attempt and duplicate event IDs; cap payload sizes and rate. Save terminal events durably even if no browser listens.

## Edit commands

Envelope: `{operation_id, expected_document_revision, expected_config_revision?, type, payload}` plus primary `If-Match`. Changes to config require its precondition too. Return committed revision(s) synchronously for small pure operations; enqueue heavy commands with `202`. Serialize operations per project and store results durably.

Typed operations must cover: phrase/model/original decisions; transcript text/speaker/language corrections; SRT synchronization; term approval/rejection/integration; pronunciation/number candidates and sentence edits; visual source/target changes, inclusion/done/accept/reject, manual region geometry, hide/display spans, merges/splits, families/regrouping, transfers, similarity propagation, OCR rerun/insertion, harmonization, settings, and undo. Preserve the existing action-specific semantics; names alone are not permission to bypass domain validation.

Expensive operations return a proposal bound to the reference signatures and revision. Apply validates that frozen proposal again. No client-provided proposal can smuggle an arbitrary replacement document. Bulk actions have configured item limits and retain one-batch undo boundaries. Keep user draft text distinct from saved text and model text.

## Import/export boundary

Existing raw JSON may contain workstation paths and sibling discovery hints. Import requires an explicit mapping from referenced media/config/review images to owner-approved uploaded assets. Validate JSON kind/schema, finite timestamps/geometry, unique IDs, references, byte/depth/item limits, and configured data-only extensions. Keep unknown inert domain fields for round-trip compatibility. Reject code-bearing/global config overrides and unresolved file access before scheduling.

Export manifests use relative references for supported file-bearing fields, bundle selected assets explicitly, and retain source provenance as inert metadata. Do not recursively rewrite all strings, strip arbitrary fields, or silently include siblings. Raw private diagnostic exports are an explicit separate owner-authorized action. Never unzip arbitrary uploaded archives in the first release; multi-file imports use a manifest and individually validated uploads.
