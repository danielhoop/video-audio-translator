# AWS planning handoff — resumed and completed

The user explicitly resumed planning on 2026-11-04. This supersedes the earlier stopped/incomplete handoff. The requested `aws/` and `aws/tasks/` layout and `a` task prefixes are retained.

## Completed planning

[AWS-MASTER](AWS-MASTER.md) now indexes all 50 task files: a001–a046 plus a97–a100. Requirements, implementation details, dependencies and acceptance criteria are written per task. [Execution decisions](AWS-DECISIONS.md) resolves technical defaults and [verification](AWS-VERIFICATION.md) specifies release gates. The baseline master/README link this extension. Architecture, workers, files and metering documents remain the shared contracts.

## Next work

Implement individual tasks in dependency order, beginning with provider seam a97 and AWS contracts a001. No application code, infrastructure, OAuth, payments or real inference was executed as part of planning.

## Values still requiring owner/operator decisions

Before sandbox deployment choose account/region, budget, approved instances/images/models, quotas and deployment authorization. Before paid launch choose actual rates/currency, cancellation/refund policy, tax/invoice requirements, retention/restore objectives, real OIDC issuer and collection method. These are explicit gates in AWS-DECISIONS, not missing task specifications. Automatic payment, Spot, EFS, warm previews, offload and storage/egress pricing remain separately selected optional tasks.

## Evidence

[PLAN-VALIDATION](PLAN-VALIDATION.md) records structural checks. It does not claim cloud correctness or implementation completion. Recheck AWS availability, prices, quotas and runtime compatibility during implementation; real IAM/scaling/restore/billing acceptance requires actual authorized evidence.
