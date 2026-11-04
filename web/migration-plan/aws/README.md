# AWS migration plan

Start with [AWS-MASTER](AWS-MASTER.md): 46 port tasks and four capacity tasks, all prefixed `a`.

- [Architecture](AWS-ARCHITECTURE.md): service mapping and CLI preservation.
- [Worker lifecycle](AWS-WORKER-LIFECYCLE.md): demand, capacity, startup, shutdown and failure.
- [Files](AWS-FILES.md): private S3/local scratch, checkpoints and optional EFS.
- [Metering and billing](AWS-METERING-BILLING.md): customer runtime, funding, credits and statements.
- [Execution decisions](AWS-DECISIONS.md): concrete protocols/defaults and launch decision gates.
- [Verification](AWS-VERIFICATION.md): implementation evidence and acceptance gates.
- [Capacity contract](WORKER-CAPACITY.md): portable executor boundary.

Planning is complete; every implementation task remains planned. Actual deployment values and commercial terms are listed at explicit gates. No infrastructure or billing was activated.
