# AWS files, model supply and local CLI workspaces

Read [architecture](AWS-ARCHITECTURE.md), [lifecycle](AWS-WORKER-LIFECYCLE.md), and [AWS tasks](AWS-MASTER.md). S3 is canonical object storage; local worker paths are execution details. Domain JSON remains versioned JSON, not database segment rows.

## Storage layout

```text
private-artifacts-bucket/
  users/<internal-uuid>/projects/<project-uuid>/
    incoming/<upload-uuid>/...
    assets/<asset-uuid>/original/...
    documents/<document-uuid>/revisions/<revision-uuid>/...
    attempts/<app-attempt-uuid>/<execution-uuid>/candidate/...
    recovery/<job-uuid>/<recovery-generation>/...
    clips/<existing-native-cache-key>/...
    previews/<preview-id>/...
    exports/<export-id>/...
approved-model-bucket/
  manifests/<model-version>/...
  blobs/<approved-model-version>/...
audit-and-cost-bucket/  # separate restricted permissions and retention
```

Store bucket/key/**VersionId**/size/application hash in artifact manifests; ETag is an opaque storage token and is not universally the file hash, especially for multipart/encrypted objects. Preserve the existing native cache key algorithm and calculate independent transport integrity metadata. [S3 integrity checks](https://docs.aws.amazon.com/AmazonS3/latest/userguide/checking-object-integrity-upload.html).

Use private general-purpose S3 with public access blocked, restrictive IAM/bucket policies, transport encryption, configured at-rest encryption and versioning/lifecycle/backup policies. JSON/media object keys are logical identities; do not embed email, customer display names, absolute mount paths or original untrusted filenames as authority. S3 has per-object strong consistency, but that does not create an atomic JSON/SRT/media multi-object transaction. [S3 consistency and versioning](https://docs.aws.amazon.com/AmazonS3/latest/userguide/Welcome.html).

## Browser uploads

1. Authenticated API checks project ownership, file kind, known size, storage quota and upload limits; reserves space and creates a unique upload record/key.
2. API initiates an approved single/multipart upload and issues short-lived URLs for the exact upload ID, object key and allowed parts. For appropriate small files use a policy that enforces length/checksum constraints. The browser receives no AWS-wide credentials.
3. Browser uploads directly to S3. Coordinator controls final multipart completion, validates part list, actual object size/version/checksum and quota, then performs bounded file-kind/media/schema validation before creating a ready asset. A browser “done” callback is not proof.
4. Pin the completed version and copy/promote into a publisher-controlled immutable namespace or otherwise prevent reuse of an upload URL from changing accepted bytes. Unaccepted incoming bytes never become executable inputs.
5. Abort abandoned multipart uploads, expire staging objects, reconcile reservations and expose honest retry/validation status. Protect deletion against still-valid upload URLs recreating staging bytes; those bytes cannot recreate a tombstoned project.

Presigned URLs are bearer capabilities, may be reused before expiry, and an upload to an existing key can replace it. Restrict expiry, unique keys, headers/policies and exact accepted versions; never describe them as automatically single-use. Multipart URL availability also does not by itself enforce a strict account-dollar ingress cap: bound issued parts, use supported request size controls, validate/reject actual bytes, and include temporary rejected uploads/request costs in platform exposure. [Presigned URL behavior](https://docs.aws.amazon.com/AmazonS3/latest/userguide/using-presigned-url.html).

## Worker file access without a shared mount

The job's small base IAM role cannot list/read the customer bucket or assume a broader data role. After redeeming its one-time dispatch capability and receiving an active attempt permit, the worker requests access through a private coordinator broker. The broker validates the job's immutable input manifest and fence, then grants narrowly scoped, short-lived exact-key/version reads and attempt-prefix writes. It does not sign arbitrary user-supplied S3 keys. Renew access only for the still-authorized attempt. Grant approved model reads separately.

Do not give a shared worker role broad S3 permissions and assume a session policy it voluntarily chooses will enforce tenancy. Workers must not be able to omit that restriction and obtain broad access. Alternative future broker-issued STS sessions require a genuinely non-bypassable role/session policy design and IAM tests. A task environment's claimed user ID/Batch job ID is not authentication.

Worker flow:

```text
receive assigned execution -> redeem permit -> fetch exact manifest
-> bounded hydrate verified bytes -> rebase known JSON/config paths
-> existing CLI in private local workspace
-> periodic complete checkpoint uploads -> close outputs
-> upload candidate objects/manifest -> publisher validates and commits
-> clean local scratch -> container exits
```

Use encrypted job scratch on EBS/local storage with enforced byte/inode limits. Keep original media read-only and writable JSON copies separate. Hydrate only selected inputs/images/config dependencies, preserve range origins and source provenance, and reject unresolved/foreign nested paths. A single job can continue through the entire existing internal pipeline without S3 transfers between every stage. Upload complete stage evidence when finished, even if a later stage fails.

Keep models available before useful execution. Operator-built images/manifests pin runtime and model identities; approved lazy model transfer to local cache is storage provisioning, not arbitrary model setup consent. No dynamic pip, GitHub/Hugging Face URL selection or dependency restart inside a customer job. Model loading into memory may be a disclosed per-job execution phase; image pull, generic host boot and approved cache hydration are platform setup in the proposed billing policy. Benchmark small-image-plus-versioned-model-download against larger prebuilt images; no assumption that baking gigabytes into every image is cheaper.

## Recovery that survives shutdown

Local FLACs/journals disappear with a stopped ephemeral worker. Export complete, closed native clips and consistent journal snapshots during execution, with generation/identity/sequence/hash in a recovery manifest. Do not upload an actively appended JSONL as if its last line were durable, or overwrite a shared latest file without a validated generation. Reuse existing model/text/speed/runtime signature checks; rebasing a path must not falsify native input identity. Preserve a stable workspace convention where possible, and rerun safely if portability cannot be proven.

A replacement worker downloads only a complete validated recovery generation. A missing final Spot notice can lose the latest local interval; periodic snapshot cadence bounds this loss. The failed attempt and platform cost remain recorded. Retain earlier completed stage groups, private clips and provider-call evidence; do not repeat an uncertain external call simply because the host terminated.

Store many small files sensibly: bound parallel S3 transfers and optionally package a recovery generation with an explicit safe manifest. Validate archives against traversal/size limits if internal packaging is introduced; do not make arbitrary uploaded archives executable/importable. Measure S3 request/KMS overhead and avoid rescanning all user prefixes for each clip lookup.

## Accepted publication

Workers can write only candidate/recovery namespaces; they cannot advance accepted heads. Publisher verifies active fence, bound input revision, full object manifest, hashes/versions/sizes, safe references and complete-stage status. It creates immutable publisher-controlled accepted objects and a complete group manifest. PostgreSQL then registers the group and conditionally advances document/config heads in one transaction. Failure after uploading objects but before DB commit leaves recoverable orphans, not a successful mixed group.

Use immutable unique keys and appropriate conditional writes to prevent accidental replacement. S3 supports create-if-absent `If-None-Match` on supported write/completion APIs; check SDK/API behavior, enforce relevant policy and handle precondition/conflict errors. These checks complement, rather than replace, the database head/fence transaction. [Conditional writes](https://docs.aws.amazon.com/AmazonS3/latest/userguide/conditional-writes.html).

The publisher's candidate bytes must remain pinned to exact object versions through validation/copy; worker credentials expiring does not make mutable candidate keys immutable. Post-publication overwrites of staging objects cannot change accepted revisions.

## Download, playback and access expiry

API authorizes logical artifact/revision IDs before issuing short-lived S3 GET URLs or a CloudFront signed URL/cookie scoped to the precise permitted path/version. Support range/seek/CORS/caption and content-disposition tests. Avoid a wildcard cookie granting the entire `users/` tree. Static-client caching is independent of private media/API caching.

Signed URLs remain usable by whoever holds them until their validity ends unless additional revocation controls apply. Logout stops new capability issuance but does not instantly revoke every previously minted S3 URL. Use short media TTLs, avoid URL/token logging, and document this boundary. For workflows requiring immediate per-request revocation, keep authenticated proxy delivery rather than claiming direct links have that guarantee. Project deletion removes bytes/versions according to policy and blocks new URLs; a cached/private CDN copy needs corresponding expiry/invalidation handling.

## Optional mounted-drive bridge

If minimizing file-adapter work is necessary, a Linux EFS shared mount can provide the existing root-relative layout to several servers. It supports concurrent NFS clients in a VPC; configure per-AZ mount targets, access points/permissions and encryption, and benchmark clip/image/seek behavior. EFS is not a Windows SMB drive. [How EFS works](https://docs.aws.amazon.com/efs/latest/ug/how-it-works.html).

Choose one canonical content backend at a time. Recommended AWS target is S3 plus local scratch; an optional EFS bridge has its own task and must not introduce uncoordinated dual writes or move SQLite onto a network filesystem. If Windows-native workers become required, evaluate an appropriate FSx/SMB design separately rather than assuming EFS mounts on them unchanged.

## Retention and erasure

Versioning is recovery protection, not a complete backup plan or instant erasure. Delete explicit versions, multipart uploads, abandoned candidates, private caches, exports and associated CDN state under a tombstoned owner/project. Keep financial/audit records under a separate documented retention policy with minimal content; don't delete an invoice ledger to make storage cleanup pass. Backups and replicated versions have explicit retention/restore/erasure rules. Test restore into another region/root only where residency policy allows it.
