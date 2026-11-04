# Migration plan: desktop/CLI to multi-user web

Start with [MASTER.md](MASTER.md), which links every task and declares dependencies and release gates. Give an implementing model one task file plus its prerequisites; use [VERIFICATION.md](VERIFICATION.md) for independent review.

The additional [AWS migration plan](aws/AWS-MASTER.md) contains all 50 AWS/capacity task references, architecture, autoscaling, storage and usage billing contracts. [AWS verification](aws/AWS-VERIFICATION.md) defines its release gates.

| Document | Purpose |
| --- | --- |
| [Architecture](ARCHITECTURE.md) | Browser/coordinator/CLI workers, user storage, network mounts, concurrency, deployment and OAuth boundary |
| [Contracts](CONTRACTS.md) | Metadata entities, endpoints, jobs/events, editing preconditions and import/export rules |
| [Codebase analysis](CODEBASE.md) | Current modules, commands, reusable components, desktop coupling and regression test map |
| [Master task list](MASTER.md) | Complete task references, dependencies, status and delivery sequence |
| [Verification](VERIFICATION.md) | Implementer/reviewer handoff, test layers and release acceptance gates |
| [Decisions and operations](DECISIONS.md) | Recommended defaults, unresolved deployment choices, costs, licensing, retention and scaling |

The recommendation is to keep processing in Python and the CLI, add a thin coordinator and browser UI, retain private per-user JSON/media, and use SQLite for metadata. Additional processing servers can share a network mount; they communicate with the coordinator over an authenticated API and never directly open its SQLite database.

All tasks are planned. This deliverable changes documentation only and does not implement or deploy the web application. OAuth integration is a later, explicitly marked release; internal identity and ownership are designed from the beginning.
