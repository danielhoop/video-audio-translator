# AWS implementation and release verification

All tasks in [AWS-MASTER](AWS-MASTER.md) remain planned. The deliverable is a reviewed planning structure, not deployed/tested infrastructure. Reuse [baseline verification](../VERIFICATION.md) and preserve unrelated working-tree changes.

## Per-task evidence

Take one task and its actual prerequisites. Read its requirement, proposed modules and shared contracts before editing. Record changed files, exact commands/versions, fixture hashes, pass/fail cases, skipped checks, cloud resource IDs where relevant, costs incurred and reviewer verdict. Use `evidence/<task-id>.md`. Do not replace domain logic with mocks merely to satisfy a route test.

Run focused unittest discovery, affected baseline tests, IaC formatting/validation/plan checks and client typecheck/build/browser tests appropriate to the change. CI uses synthetic files, fake provider responses, fake clocks and spawned fake CLI children; no default downloads, cloud apply, real media disclosure or payment charge. Real AWS IAM/scale/restore evidence needs an explicitly authorized isolated account with bounded resources and cleanup/remaining-cost reporting.

## Gates and required evidence

| Gate | Task evidence | Pass requirement |
| --- | --- | --- |
| Foundation | a001–a017 and capacity a97–a100 as dependencies demand | fixed versus managed ownership, typed specs, private data/broker, PostgreSQL concurrency and local CLI staging work |
| On-Demand execution | a018–a021, a032–a035 | actual zero-to-demand, demand beyond one worker, max/quota queue reasons, cancellation, complete publication and eventual scale-in |
| Shadow usage | a023–a029, a031, a036–a037, a044 | replay yields identical usage/statements; no customer collection; acknowledged intervals separate from idle/cost export |
| Paid release | a034, a038, a043–a046 and transitive prerequisites | real identity, accepted actual prices/policies, funding/stop rules, tested restore/cutover, chosen settlement method, independent go/no-go |
| Optional features | a022, a030, a039–a042 individually | evidence specific to the selected feature; not mandatory for On-Demand shadow release |

Ranges above describe evidence families, not a requirement to implement every task before beginning a lower-level slice. The master DAG supplies execution order. Automatic payment collection adds a030; manual/prepaid collection must have a documented audited funding/settlement process instead.

## Scenarios reviewers must exercise

- Two owners with identical filenames and nested IDs; denied cross-owner API/object-version/thumbnail/range/event/broker/invoice requests. Client values never select roles, model URLs, executables, prices or runtime.
- Lost SubmitJob response, duplicate external starts and one successful bootstrap redemption; duplicate/reordered AWS events and stale generation publication; startup without correct model/GPU/permissions.
- Real capacity observation from zero to more than one GPU slot, with CPU queue separation, queued-at-ceiling reasons and return toward zero. Include starting resources and account quota shortage. No utilization-only scaling claim.
- SIGKILL without final heartbeat, coordinator/API outage, last-credit races, supervisor permit expiry and cancellation-versus-completion. Missing evidence never becomes unlimited charged time.
- Interrupted multipart, version overwrite after URL issuance, journal partial tail, candidate mutation after validation, crash between object preparation and DB head commit. Only old/new complete groups are visible.
- Recovery on another worker/root, native signature mismatch fallback, Spot with no final warning when selected, and previously completed stage delivery after later failure.
- Exact amount/rate snapshots and invoice rounding, failed-stage write-off, reused clips, user rerun, cancellation policy, replayed statements and late adjustment. Customer usage and delayed AWS cost reconciliation stay separate.
- Restore DB/manifests/ledger into isolation and rehearse one-provider cutover/rollback with cloud-created revisions. No double primary or repeat payment.

## Planning validation versus implementation

Validate task ID/file prefixes, one index row per file, local links, baseline references, DAG cycles and inclusion of all 46 handoff outline topics plus four capacity tasks. Recheck current AWS facts before implementation; the primary service references remain linked in architecture/lifecycle/storage documents. Actual rates/region/quotas/instance availability are deployment inputs, not assertions of this plan. Track residual values at the decision gates rather than pretending they were approved.
