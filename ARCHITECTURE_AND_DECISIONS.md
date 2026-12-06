# Architecture and decisions

Evidence for every claim below is in [EVIDENCE.md](EVIDENCE.md)

## Task 1 — Containerize the workloads

### Decision 1: one shared image with different commands

- **Why:** one Dockerfile, one build and one layer cache. The API, the worker and the runner run the same code, so their versions cannot drift. The services differ only by `command` in `compose.yaml`. The runner runs the three pipeline steps as subprocesses inside its one container.
- **Alternative:** per-service images, each with its own libraries (API, worker, preprocess, ml_infer, db_update). Each image would be smaller and carry only what it needs, but it means five builds and version skew between services that share code.
- **Trade-off:** every service carries all dependencies (273 MB image, measured), and API and worker share code paths, so a dependency change rebuilds and restarts everything. The task allows the shared approach; the simpler build was chosen.

