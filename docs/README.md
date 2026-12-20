# Documentation Index

This directory is the engineering reference for Tune Fetcher v1.

## Read in this order

1. [PRD](PRD.md) — what the service is expected to do and what it must not do.
2. [Architecture](ARCHITECTURE.md) — service boundaries, runtime components and workflows.
3. [Technical Stack](TECH_STACK.md) — frozen technologies and implementation constraints.
4. [API Contract](API_CONTRACT.md) — endpoints, schemas, job lifecycle and error semantics.
5. [Sync In It Integration](INTEGRATION.md) — how the two repositories communicate.
6. [Security](SECURITY.md) — service authentication, URL policy, isolation and retention.
7. [Testing](TESTING.md) — automated and manual verification requirements.
8. [Roadmap](ROADMAP.md) — implementation sequence and phase exit criteria.
9. [Decision Register](DECISIONS.md) — accepted architecture decisions.
10. [Discovery Register](DISCOVERY.md) — issues that remain external prerequisites.
11. [Operations](OPERATIONS.md) — runtime configuration and deployment.
12. [Contributor Roadmap](CONTRIBUTOR_ROADMAP.md) — how to divide and integrate work.

## Source-of-truth rules

- This documentation set is the v1 engineering baseline.
- The root [README](../README.md) gives the project snapshot and quick orientation.
- [DECISIONS.md](DECISIONS.md) records decisions. An implementation change that contradicts a frozen decision requires a superseding ADR.
- [DISCOVERY.md](DISCOVERY.md) records unresolved prerequisites; an open item is not a decision.
- [API_CONTRACT.md](API_CONTRACT.md) and [INTEGRATION.md](INTEGRATION.md) are the public service boundary. Keep them synchronized with implementation and Sync In It.
- A roadmap item marked planned or in progress is not proof that the feature exists.

## Status vocabulary

| Status | Meaning |
|---|---|
| Frozen | Accepted for v1; change only through a superseding decision |
| Open | Needs an owner or external confirmation |
| Planned | Not implemented; scheduled in the roadmap |
| Implemented | Present in the repository and backed by tests |
| Verified | Tested against the stated acceptance criteria |

Phases 1–3 are merged to `main`. Phase 4 storage and cleanup work is under review on `feat/phase-4-r2-artifacts`; consult ROADMAP.md for CI and external acceptance status.
