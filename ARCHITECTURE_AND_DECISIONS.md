# Architecture and decisions

Evidence for every claim below is in [EVIDENCE.md](EVIDENCE.md)

## Task 1 — Containerize the workloads

### Decision 1: one shared image with different commands

- **Why:** one Dockerfile, one build and one layer cache. The API, the worker and the runner run the same code, so their versions cannot drift. The services differ only by `command` in `compose.yaml`. The runner runs the three pipeline steps as subprocesses inside its one container.
- **Alternative:** per-service images, each with its own libraries (API, worker, preprocess, ml_infer, db_update). Each image would be smaller and carry only what it needs, but it means five builds and version skew between services that share code.
- **Trade-off:** every service carries all dependencies (273 MB image, measured), and API and worker share code paths, so a dependency change rebuilds and restarts everything. The task allows the shared approach; the simpler build was chosen.

## Task 2 — Verify an experiment

### Decision 2: verification gate that runs the pipeline as a subprocess

- **Why:** `tests/e2e_verify.py` runs `scripts.run_local` as a subprocess with a fresh experiment ID, so stale rows cannot pass. The expected digest is computed from the fixture before the run (or supplied), never taken from the output rows. A monotonic 180 s timeout kills the whole process tree. Then PostgreSQL (five rows, image-001 to image-005, digest match) and MongoDB (`COMPLETED`, `result_count=5`) are checked. Exit contract: 0 when all checks pass; 1 on analysis failure, timeout or wrong results.
- **Alternative:** verify an existing experiment after the fact using DB timestamps. Rejected: stale results could pass, DB timestamps are not monotonic, and nothing enforces a timeout.
- **Trade-off:** the gate re-runs the whole pipeline (11.8 s measured for five images), so it is slower than a read-only check. In return it proves the run that just happened.

