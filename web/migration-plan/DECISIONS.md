# Decisions, operating concerns, and later choices

These recommendations let implementation proceed without asking for every routine choice. Confirm deployment-specific values before the corresponding release; they are not hidden blockers to writing the foundation.

## Chosen defaults

| Topic | Initial choice | Revisit when |
| --- | --- | --- |
| Backend | FastAPI coordinator in existing Python package, optional install extra | measured incompatibility with current runtimes |
| Client | TypeScript + React static SPA; same-origin API | proven need for a different UI stack; no SEO/SSR need today |
| Domain storage | JSON schema 1.0 plus original media, under internal-user UUID | content indexing requirements justify derived indexes |
| Metadata | local SQLite on one active coordinator | multiple active coordinators or sustained write bottlenecks |
| Jobs | coordinator-owned durable queue with transactional claims; Python workers | external durable broker provides a measured benefit |
| Parallelism | multiple worker servers, shared artifact mount, host-local model caches | bandwidth/model provisioning measurements suggest another layout |
| GPU | one heavy process per physical GPU initially | measured safe memory budgets on representative models |
| Authentication | explicit development mock sessions; stable internal IDs | real OIDC before untrusted/public deployment |
| Sharing | one owner per project, no sharing | collaboration is requested; add membership policy rather than changing directory identity |
| Retry | explicit infrastructure retry; preserve current model-specific bounded retries | billing policy permits uncertain-call retry |
| Publication | immutable versions and complete manifests; coordinator alone advances heads | object storage can replace filesystem storage through the same abstraction |
| Events | durable SSE + polling fallback | actual bidirectional low-latency need |
| Desktop interoperability | explicit import/export and separate workspaces | a coordinated desktop client protocol is requested |
| Provider adapters | local-model only by default | operator provisions service credentials, consent and cost limits |

## Things worth deciding before deployment

- **Audience and exposure:** local trusted testing, private team deployment, or public tenants? Mock sessions support testing multiple users but are not production authentication.
- **Host operating systems:** retain Windows development support; choose Linux or Windows worker images based on actual model/native-runtime smoke tests. Shared mount path strings must not depend on that choice.
- **Network storage:** which SMB/NFS/storage service, access controls, same-volume rename behavior, throughput, visibility lag, durability and backup tooling? Measure a representative upload, many small OCR images/FLAC clips, and long render output. A shared drive is compute infrastructure, not a queue or distributed lock service.
- **Limits:** configure upload/project/user byte limits, source duration/resolution, simultaneous and queued jobs, CPU/render threads, GPU slots, preview sizes and retention. Begin conservatively and make limits operator settings. UI must report limits before a lengthy upload where possible.
- **Retention:** originals and final revisions remain until explicit owner deletion by default. Failed attempt data and caches use an operator-configured policy that preserves recovery for a stated window. Do not silently garbage-collect user originals. Show deletion/retention state to users.
- **Backup objectives:** select recovery point/time targets and who can restore; test a restore into a different mount root and a different machine. SQLite and JSON manifests must agree after recovery. Backups contain private media and require the same access controls.
- **Provider credentials/costs:** server-owned account versus later user-supplied account; no implicit use of the developer's personal Codex login. Retry reservations must include uncertain/provider calls. Hosted TTS proposals must respect the project's USD 5/audio-hour ceiling including retries; price verification belongs to that later implementation, not an assumed estimate here.
- **Licenses and content rights:** record model/runtime/font/dictionary license identifiers from approved bundled manifests and obtain an operator decision before commercial deployment. The existing project identifies Silero v5_6_ru as CC BY-NC 4.0; do not assume every bundled voice/model can be commercially offered. This plan does not perform a license audit or provide legal clearance.
- **Privacy:** local versus externally submitted content, encrypted transport/storage/backups, log visibility, retention and erasure. Show which approved backend sends text outside the server before enabling it.
- **UX priorities:** release narration first, then speech review and visual parity. Desktop remains the fallback until feature-level parity is checked. Do not silently remove advanced frame/terminology workflows to simplify the web release.
- **Browser/media support:** supported browsers, maximum table sizes, playback codecs, source proxy policy, and accessibility/keyboard expectations. A successful MP4 download is not proof that in-browser seeking or selected-track playback works.
- **Authentication provider:** issuer/tenant, logout/session duration and explicit account linking procedure. The mock user's internal ID must be retained through a deliberate link, not by trusting a matching email address.

## Operational failure behavior

| Failure | Required behavior |
| --- | --- |
| Browser closes/reconnects | job continues; reconnect replays durable events; unsaved draft warning before navigation |
| Worker crashes or disconnects | lease expires; old fence cannot publish; retain complete checkpoints and candidate outputs; explicit retry |
| CLI fails after transcription | keep/register completed transcription manifest; expose retry from saved source revision |
| Shared mount unavailable | fail/defer storage access; do not classify inaccessible files as deleted; reject head publication |
| Coordinator restarts | reconstruct leases/operations; reconcile manifests; never duplicate accepted publications |
| Two tabs edit a document | one valid CAS commit; the stale tab gets conflict and keeps its draft |
| Source changes during translation | retain result for its original source revision; do not replace current target silently |
| Disk/quota exhausted | stop bounded writes; no partial success; retain old heads and a recoverable operation record |
| JSON succeeds but SRT/config preparation fails | do not expose a mixed web revision group; report failure and retained candidate data |
| GPU unavailable | specific setup/resource error; preserve requested hardware and offer an explicit CPU resubmission |
| Provider call times out | uncertain-call state and evidence; no unlimited automatic retry or unreserved spending |
| Owner requests deletion during a job | revoke publish authority, cancel/drain worker, tombstone resources, then retryable cleanup |

## Deliberately later

PostgreSQL, Redis/Celery, Kubernetes, S3/object storage, multiple active coordinators, organizations/sharing, billing, per-user provider credentials, mobile parity, automatic model marketplace installation, and real-time collaborative merges are not prerequisites. Preserve abstraction seams for storage, identity, repositories, and worker protocol without building all alternatives now.

## AWS extension

The separate [AWS migration master](aws/AWS-MASTER.md) covers elastic CPU/GPU workers, private object storage, PostgreSQL metadata and usage billing. It extends the local/shared-drive profile; cloud/billing choices previously deferred here are addressed there. All AWS task IDs use the `a` prefix.
