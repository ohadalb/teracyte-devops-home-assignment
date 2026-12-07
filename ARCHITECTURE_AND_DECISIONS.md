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

## Task 3 — Model delivery and Dev support

The diagram shows the production target. Nodes marked **(repo)** run in this repository today: locally and in GitHub Actions, with a directory registry under `data/` in place of object storage. Everything else is design only.

```mermaid
flowchart TD
  subgraph W1["1. Data/ML: ci-data-ml.yml + cloud training"]
    NB["Notebook iteration<br/>push code/config to Git, never weights"]
    UT["Fail-fast unit tests (repo)<br/>test_model_lifecycle, test_model_handoff"]
    AUTH["OIDC / workload identity<br/>keyless"]
    PRE["Parallel CPU/Spot preprocessing<br/>skip image IDs already in the manifest"]
    GPU["GPU training pod<br/>initContainer prefetch, sized /dev/shm<br/>checkpoints to storage (Spot-safe)"]
    CLN["Emit model.json + evaluation.json<br/>terminate the GPU pod"]
    GATE{"Handoff gate (repo)<br/>model_handoff publish<br/>load/predict shape, test_mse &lt; baseline,<br/>test_mse &lt;= max, SHA-256"}
    REJ["REJECTED, exit 1<br/>nothing published"]
    NB --> UT --> AUTH --> PRE --> GPU --> CLN --> GATE
    GATE -- fail --> REJ
  end

  OS[("Object storage (S3 / Azure Blob)<br/>processed data, checkpoints<br/>published/&lt;version&gt;/ immutable:<br/>model.json, evaluation.json,<br/>handoff.json status=published")]
  PRE --> OS
  GPU --> OS
  GATE -- pass --> OS

  subgraph W2["2. Promotion and rollback"]
    PROM["workflow_dispatch / GitOps PR<br/>model_handoff promote (repo)<br/>verify SHA-256, write production.json"]
    CFG["Runtime config: MODEL_PATH<br/>no image rebuild"]
    RB["Rollback: promote the previous<br/>immutable version"]
    PROM --> CFG
    RB --> CFG
  end
  OS --> PROM

  subgraph W3["3. Dev: ci-core-dev.yml"]
    DUT["Unit tests (repo)"]
    FIX["Consumer check (repo)<br/>model_handoff check on static fixture"]
    E2E["docker compose E2E (repo)<br/>tests.e2e_verify"]
    IMG["Push app image to ECR/ACR"]
    DUT --> FIX --> E2E --> IMG
  end

  subgraph RT["Production Analysis Pipeline (Dev owned)"]
    PP["preprocess<br/>images → masks"]
    INF["ml_infer<br/>loads MODEL_PATH, records its SHA-256"]
    DBU["db_update"]
    PG[("PostgreSQL<br/>image_metrics.model_sha256")]
    MG[("MongoDB<br/>status, result_count")]
    PP --> INF --> DBU
    DBU --> PG
    DBU --> MG
  end
  IMG == "App code & image<br/>(verified via E2E fixture)" ==> RT
  CFG == "Approved weights config" ==> INF

subgraph W4["4. Infrastructure: .github/actions/terraform-validate"]
    TFV["Repo CI (offline, no creds):<br/>fmt -check, init -backend=false, validate"]
    TFP["Future Production Extension (out of repo CI):<br/>OIDC plan on PR, apply on merge to main"]
    TFV -. future prod .-> TFP
  end
  TFP -. provisions .-> OS
  TFP -. provisions .-> RT
```

| Workflow | Trigger | In this repo | Production extension |
|---|---|---|---|
| 1. Data/ML (`ci-data-ml.yml`) | `examples/model_lifecycle/**`, handoff/model tests, shared scripts, `workflow_dispatch` | Unit tests, train, `publish` gate, helper load, pipeline run with the candidate, registry uploaded as a CI artifact | OIDC, CPU/Spot preprocessing, GPU pod with checkpoints, publication to object storage |
| 2. Promotion / rollback | Manual: `workflow_dispatch` or a GitOps PR | `model_handoff promote` / `show` run by hand | A promotion workflow that writes `MODEL_PATH` into the runtime config |
| 3. Dev (`ci-core-dev.yml`) | `services/**`, `pipelines/**`, `scripts/**`, `tests/**`, `Dockerfile`, `compose.yaml`, `requirements*.txt` | Unit tests, image build, compose E2E, static-fixture consumer check. No image push | Push the image to ECR/ACR |
| 4. Infrastructure (`terraform-validate`) | `infra/**` | Offline `fmt`/`init -backend=false`/`validate`; no credentials, plan or apply. Skipped until Task 5 adds `infra/*.tf` | OIDC `plan` on PR, `apply` on merge to `main` |

The two thick arrows meet at runtime: Dev CI delivers the verified app code and image, and promotion delivers only `MODEL_PATH`. A new model therefore never requires rebuilding the container.

The digest in `handoff.json` is checked three times: `promote` verifies it against the file; `ml_infer` hashes the file it actually loads; `db_update` stores that hash in PostgreSQL. MongoDB holds only the experiment status and result count.

### Cloud portability

The artifacts are open JSON (`model.json`, `evaluation.json`, `handoff.json`), and every location is a path: `--registry` and `MODEL_PATH`. There is no dependency on a proprietary ML registry such as Azure ML. Model artifacts are stored separately from container images (ECR/ACR), so a new model never needs an image rebuild. Moving provider changes the storage URI, the identity binding and the job runner definition, not the training or consumption code.

### Repository ownership

| Owner | Paths |
|---|---|
| Data/ML | `examples/model_lifecycle/`, `tests/test_model_lifecycle.py` |
| Dev | `services/api/`, `pipelines/steps/`, `infra/`, `.github/actions/terraform-validate/`, `tests/fixtures/consumer-model/` |
| Shared | `scripts/run_local.py`, `scripts/model_handoff.py`, `tests/e2e_verify.py`, `tests/test_model_handoff.py`, `requirements*.txt`, `Dockerfile`, `compose.yaml`, `.env.example` (`MODEL_PATH`), the `handoff.json` contract |

- **Reproducible training:** fixed dataset seed (2026), the same container image and pinned dependency ranges. The dataset name, seed and row counts are recorded in `evaluation.json` and `handoff.json`.
- **Experiment comparison:** each candidate's `evaluation.json` reports `test_mse` against the training-mean baseline on the same held-out rows.

### Handoff contract (`handoff.json`)

- **Artifact location and version:** `artifact.path` relative to `registry/<version>/`, and `version`.
- **Expected digest:** `artifact.sha256`, checked by `promote` against the file, and used by `tests/e2e_verify` to compare with the `model_sha256` recorded in PostgreSQL.
- **Input/output expectations:** `contract.feature_names`, input shape `[n, 2]` float64, output shape `[n]` float64.
- **Evaluation results and threshold:** `evaluation.test_mse`, `evaluation.baseline_test_mse`, `gate.max_test_mse`.

Publication never selects a model. Promotion (`promote`) checks the handoff status and the digest, then writes `production.json` atomically with `os.replace`. Rollback is promoting an older version; `production.json` records `previous_version`. The rollback path is not exercised in the demonstration.

Moving training and storage to another provider changes the registry location (`--registry` or `MODEL_PATH` pointing at the new prefix), the credentials, and the job runner definition. The training and consumption code stays the same, because it reads only the open JSON format and file paths.


### Decision 3: choose the model with configuration (`MODEL_PATH`), not inside the image

- **Why:** the model and the app change at different speeds. Keeping the model out of the image means a new model is only a config change: no rebuild and no redeploy of the code.
- **Alternative:** copy `model.json` into the Docker image at build time. One file to deploy, and the image always has a model.
- **Trade-off:** the running container now depends on the configured path existing and being readable. This is why the digest is recorded in PostgreSQL: it shows which model really ran.

### Decision 4: publish and promote are two separate steps

- **Why:** passing the gate proves a model is *good enough*, not that it should go live now. `publish` only stores it; `promote` is a separate, deliberate action that verifies the digest again. Rollback is the same action with an older version.
- **Alternative:** auto-promote every model that passes the gate. Faster, and there's one less step.
- **Trade-off:** someone has to promote by hand, so a good model can sit unused until they do. In return, no model reaches production by accident.

### Decision 5: the SHA-256 digest identifies the model

- **Why:** a name like `v1` can be reused or edited, but the digest is computed from the file's exact bytes. It is written in `handoff.json`, checked by `promote`, recomputed by `ml_infer` and stored in every PostgreSQL result row. So "which model produced this result?" always has a provable answer.
- **Alternative:** trust the version name or folder path only.
- **Trade-off:** any byte change gives a new digest, even a harmless one such as line endings. Example: the same toy model has a different digest when written on Windows than on Linux.

### Decision 6: two CI workflows by owner; Dev uses a static fixture

- **Why:** each team's CI runs only when its own files change, and a failure points to the right team. `ci-core-dev` checks the model *format* with a small committed `model.json`, so Dev CI never runs training code. `ci-data-ml` starts only the databases and does not build the app image.
- **Alternative:** one workflow that trains, builds and tests everything on every push.
- **Trade-off:** shared files (for example `compose.yaml` and `scripts/run_local.py`) trigger both workflows. The fixture must also be updated if the handoff format changes; otherwise Dev CI could pass while real models fail.

### Decision 7: Terraform checks as a reusable composite action

- **Why:** `fmt -check`, `init -backend=false` and `validate` are written once in `.github/actions/terraform-validate/action.yml`, and each workflow calls them with one `uses:` step. A future workflow or a new Terraform folder (for example a second environment) reuses it by changing `working_directory`; the Terraform version is set in one input. The action also writes a summary table to the job page.
- **Alternative:** write the three `terraform` commands directly in `ci-core-dev.yml`. That is simpler to read in one file, and it is enough while only one workflow checks Terraform.
- **Trade-off:** one more file to know about, and the caller must check out the repo before calling the action. A composite action also can't hold the `hashFiles()` guard at job level, so the "skip until `infra/*.tf` exists" check stays in the calling workflow.
