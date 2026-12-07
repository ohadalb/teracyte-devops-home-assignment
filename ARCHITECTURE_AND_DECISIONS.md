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

## Task 4 — Cost-conscious cloud deployment


```mermaid
flowchart TD
  U["Users / lab clients"] --> LB
  NBU["Notebook users<br/>(Data/ML)"] --> HUB

  subgraph PUB["Public subnets"]
    LB["Application Load Balancer<br/>TLS termination"]
  end

  subgraph K8S["Amazon EKS — private subnets"]
    subgraph REL["Reliable on-demand node group"]
      API["api — FastAPI<br/>Deployment + HPA"]
      WRK["worker — Celery<br/>Deployment + KEDA (Redis queue depth)"]
    end
    subgraph SPOT["Spot CPU node pool — scales to 0"]
      ANA["Batch analysis Jobs<br/>preprocess → ml_infer → db_update<br/>model cache per node"]
    end
    subgraph NBP["Notebook node pool — scales to 0"]
      HUB["JupyterHub<br/>idle culling"]
    end
    subgraph GPU["GPU node pool — taint nvidia.com/gpu, scales to 0"]
      TRN["Training Jobs<br/>initContainer prefetch, /dev/shm<br/>checkpoints"]
    end
  end

  subgraph DATA["Private data subnets + VPC endpoints"]
    PG[("Amazon RDS PostgreSQL<br/>image_metrics")]
    MG[("MongoDB Atlas on AWS<br/>(or Amazon DocumentDB)<br/>experiment status")]
    RD[("Amazon ElastiCache Redis<br/>Celery broker")]
    S3[("Amazon S3<br/>raw images, masks, reports,<br/>datasets, checkpoints,<br/>published/&lt;version&gt;/ models")]
  end

  LB --> API
  API --> PG
  API --> MG
  API --> RD
  WRK --> RD
  WRK --> S3
  ANA --> S3
  ANA --> PG
  ANA --> MG
  HUB --> S3
  TRN --> S3
```

### Placement and capacity class

| Local (`compose.yaml`) | AWS | Capacity |
|---|---|---|
| `api` | EKS Deployment + ALB, HPA | **Reliable** on-demand, min 2 replicas across zones |
| `worker` + `redis` | EKS Deployment + KEDA; ElastiCache | Worker: on-demand, scales with queue depth; Redis: **reliable** managed |
| `runner` (production batch analysis) | Kubernetes Jobs on a Spot CPU pool (Karpenter) | **Spot**, scale to zero; Jobs retry, so an interruption reruns one batch |
| Notebook users | JupyterHub on EKS | **Scale to zero**, idle servers culled |
| Training workers | GPU node pool, tainted | GPU node pool, tainted | **Spot** when checkpointed, otherwise on-demand; scale to zero |
| `postgres` | RDS PostgreSQL | **Reliable**, Multi-AZ in production, automated backups |
| `mongo` | MongoDB Atlas on AWS (or Amazon DocumentDB) | **Reliable** managed |
| `data/objects`, datasets, `data/model-registry` | S3 + gateway endpoint | Storage, lifecycle tiers (Calculation 1, Task 5) |

**Why this split:** the API, the broker and the databases serve users or hold state, so losing a node would be visible or lose data. They stay on reliable capacity. Batch analysis and checkpointed training can be retried, so they can run on Spot. Notebooks, GPU nodes and the batch pool are idle most of the day, so they scale to zero.

### Calculation 1: storage policy (steady state, 30-day month, 1 GiB = 1,024 MiB)

Daily volume:
- raw: 500,000 × 10 MiB ÷ 1,024 = **4,882.81 GiB/day**
- masks: 500,000 × 1 MiB ÷ 1,024 = **488.28 GiB/day**

| Policy | Tier capacity (daily GiB × days retained) | Monthly cost |
|---|---|---|
| **Baseline:** everything hot 30 days | (4,882.81 + 488.28) × 30 = 161,132.81 GiB hot | 161,132.81 × $0.02 = **$3,222.66** |
| **Alternative:** raw hot 7 days + cool 23 days, masks hot 30 days | raw hot 4,882.81 × 7 = 34,179.69 GiB<br/>raw cool 4,882.81 × 23 = 112,304.69 GiB<br/>masks hot 488.28 × 30 = 14,648.44 GiB<br/>total 161,132.81 GiB | 34,179.69 × $0.02 = $683.59<br/>112,304.69 × $0.01 = $1,123.05<br/>14,648.44 × $0.02 = $292.97<br/>**$2,099.61** |

**Difference:** $3,222.66 − $2,099.61 = **$1,123.05/month cheaper** (−34.8%). Both policies hold the same 161,132.81 GiB; only the tier changes.

**Trade-off:** re-analysing a raw image older than 7 days reads it from the cool tier. That typically adds per-GiB retrieval charges, and cool tiers can have minimum storage durations. Re-runs on old data become slower and cost extra. **Recommendation:** use the alternative, because most re-analysis happens in the first week because of spot instances.

### Calculation 2: production analysis compute and model delivery

| Item | Formula | Result |
|---|---|---|
| On-Demand compute | 100 node-h/day × $0.20 × 30 | **$600.00/month** |
| Spot compute | 100 × 1.20 = 120 node-h/day × $0.06 × 30 | **$216.00/month** |
| Spot saving | $600 − $216 | **$384.00/month** (−64%) |
| Model transfer, no cache | 2,000 downloads × 1.5 GiB | **3,000 GiB/day** (90,000 GiB/month) |
| Model transfer, cache | 4 warmups × 1.5 GiB | **6 GiB/day** (180 GiB/month), −99.8% |

**Recommendation:** run production analysis on Spot with a per-node model cache. Even with 20% retries, Spot costs about a third of On-Demand.

**Startup benefit of the cache:** without it, every job first downloads 1.5 GiB. With it, the job checks the digest against the cached file and starts immediately. Only the first job on a fresh node pays the download.

**Cache loss on interrupted nodes:** a reclaimed Spot node loses its local cache, so the replacement node warms up again. With more interruptions, there are more than 4 warmups/day. That's still far below 2,000 downloads.

**Where network charges may apply** (no price supplied, so none is invented):
- Cross-AZ traffic between nodes and the cache.
- NAT gateway processing, if storage is reached without the S3 gateway endpoint.
- Cross-region reads, if the bucket and the cluster are in different regions.
- Internet egress, if a client downloads reports or models from outside the cloud.

### Omitted costs and risks

Not included in the two calculations:
- **Storage operations:** request charges (PUT/GET per object; 500,000 images plus 500,000 masks a day) and cool-tier retrieval.
- **Platform fees:** the EKS control-plane fee, load balancer hours, and NAT gateways.
- **Databases:** managed database instances, plus Multi-AZ standby and backup storage.
- **Operations:** monitoring/log ingestion and Redis.
- **Secrets:** AWS Secrets Manager charges per stored secret per month plus per API call. Here there are a few secrets: the PostgreSQL, MongoDB and Redis credentials. External Secrets caches them and refreshes on an interval, so the per-call charge stays small. The cost is small but recurring, and it grows with the number of environments (dev, staging, prod).
- **Jupyter (notebook users):** the worksheet covers production analysis only, not notebooks. Notebook costs are:
  - node-hours on the notebook pool while servers run (GPU notebooks cost the most);
  - one persistent EBS volume per user for the home directory, charged even when the server is stopped;
  - S3 reads of datasets.
  
  Idle culling and scale-to-zero (below) remove the compute cost when nobody works, but not the EBS volumes. Unused volumes need a retention rule.
- **Interruptions:** the 20% retry overhead is an assumption; a bad Spot day can be higher.

### GPU utilization, idle notebooks and interrupted training

- **GPU utilization:** a GPU that waits for data is paid while idle. To keep it busy:
  - prefetch the dataset into local disk with an initContainer;
  - size `/dev/shm` for the DataLoader workers;
  - watch utilization with the DCGM exporter.
  
  If utilization stays low, the fix is in data loading, not a bigger GPU.
- **Idle notebooks:** JupyterHub culls servers idle for a set time (for example 1 hour), and the notebook pool scales to zero overnight. A forgotten GPU notebook is the most common silent cost. GPU notebooks need explicit request, with a shorter idle limit.
- **Interrupted training:** on Spot, a job without checkpoints restarts from zero and pays the whole run again. Checkpointing to object storage every N minutes limits the loss to at most N minutes of GPU time, plus the checkpoint storage. Short jobs that can't checkpoint run on-demand.

### Security (short)

- **Network:** only the load balancer is public. Nodes, jobs and databases sit in private subnets. Security groups only allow load balancer → API → data stores. Object storage is reached through the S3 gateway endpoint.
- **Identity:** IRSA (IAM Roles for Service Accounts) through OIDC; there are no static keys. Least privilege per prefix: training writes `candidates/`; analysis only reads `published/`.
- **Secrets:** database and Redis credentials are kept in AWS Secrets Manager and injected at runtime by External Secrets. In this repo they come from `.env`.


### Migration outline: moving analysis, training and storage off AWS

| Step | What changes | How it is verified | Rollback |
|---|---|---|---|
| Infrastructure (Terraform) | The same tool, state handling and CI checks (`fmt`, `init`, `validate`, then `plan`/`apply`) are kept. The provider-specific modules are rewritten: S3 → the new object storage, EKS → the new Kubernetes service, RDS/ElastiCache → their equivalents, IAM/IRSA → the new identity model. CloudFormation would have to be rewritten as a different tool and language. | `terraform plan` shows the expected resources; `validate` passes in CI | The AWS stack stays untouched until cut-over |
| Secrets | Re-create the PostgreSQL, MongoDB and Redis credentials in the new provider's secret store. Rotate them, don't copy old values. Only the External Secrets `SecretStore` changes (backend and identity); pods still read the same Kubernetes Secret names. | Pods start and connect; no secret value in Git or images | Point the `SecretStore` back to AWS Secrets Manager |
| Kubernetes objects (GitOps) | Deployments, Jobs, HPA/KEDA, ConfigMaps and External Secrets live in Git, and Argo CD syncs them. The new cluster is registered in Argo CD and given a provider overlay (Kustomize/Helm values for storage class, ingress, node pools, image registry), then synced from the same Git repo. Images are copied from ECR to the new registry, or pulled from a shared registry. | Argo CD shows every app `Synced` and `Healthy` on the new cluster | Old cluster still synced from the same Git; switch traffic back |
| Configuration and credentials | Connection URLs (`POSTGRES_URL`, `MONGO_URL`, `CELERY_*`), `MODEL_PATH`, storage location, identity binding (IRSA → the new provider's workload identity) | API starts, readiness probe passes | Revert the config / Helm values |
| Data transfer | Copy S3 to the new object storage, dump/restore PostgreSQL, export/import MongoDB, copy published models with their `handoff.json` | Object counts, and the SHA-256 of each copied model must match its `handoff.json` | Keep the source read-only until cut-over |
| Analysis | Same image, new cluster and config | `tests/e2e_verify` against the new environment: 5 rows, `COMPLETED`, matching `model_sha256` | Point traffic and jobs back to the old cluster |
| Training | Same training image and Job definition on the new GPU pool | Retrain one candidate and compare its `evaluation.json` with the old run | Keep training on the old provider |

**Provider dependencies:**
- **Already provider-neutral:** the code uses only PostgreSQL, the MongoDB protocol, Redis/Celery and open JSON model files. No cloud SDK is called from business logic (no boto3, and none of the Azure ML / Cosmos / Event Grid APIs the task excludes).
- **Operational work:** Terraform per provider, identity setup, DNS/TLS, and re-tuning the autoscaler and Spot settings.
- **Why Terraform and GitOps make this easier:**
  - **Terraform:** a move rewrites the provider resources, but the workflow, the CI checks and the team's skills stay the same.
  - **Argo CD:** Git is the single source of truth, so the new cluster is rebuilt from Git instead of copied by hand. Both clusters can run side by side during cut-over.
  - **What still needs work:** the provider-specific parts, i.e. identity bindings, storage classes, the load balancer / ingress controller and node-pool settings.

### Decision 8: Amazon EKS for every workload

- **Why:**
  - One platform runs the API, the workers, the batch jobs, the notebooks and the training, with the same image and Job definitions. Because Kubernetes manifests are portable, a later move to another provider changes the cluster, not the workloads.
  - Spot pools, GPU taints and scale-to-zero are node-pool settings, not code changes.
  - Moving provider changes the cluster, not the workloads.
- **Alternative:** provider-specific managed services, for example ECS/Fargate for the API, AWS Batch for analysis, and SageMaker for training. Less to operate, but every piece is AWS-specific, so a later move rewrites the deployment of each workload.
- **Trade-off:** a Kubernetes cluster has a control-plane fee and needs platform skills to run: upgrades, autoscaler, ingress, add-ons.

### Decision 9: Spot with a node-local model cache for production analysis

- **Why:** the worksheet shows $216 vs $600 per month, even after 20% retries. The cache cuts model transfer from 3,000 to 6 GiB/day, and jobs start without a 1.5 GiB download. Analysis jobs are retried by the Job controller, and results are written only in `db_update`, which upserts (`ON CONFLICT (experiment_id, image_id) DO UPDATE` in PostgreSQL, `update_one` in MongoDB). A rerun therefore overwrites rows instead of duplicating them.
- **Alternative:** On-Demand nodes with no cache. Simpler and never interrupted.
- **Trade-off:**
  - Interruptions add latency to a batch, and a reclaimed node loses its cache.
  - That upsert must stay in place: if `db_update` were changed to a plain insert, retries would create duplicate rows.
  - The 20% overhead is the worksheet's assumption and needs measuring.

## Task 5 — Storage with Terraform

`infra/` implements the **Amazon S3** node of the Task 4 diagram, and nothing else: no network, cluster or database. Files:
- `versions.tf`: Terraform `>= 1.6, < 2.0`, AWS provider `~> 5.0`.
- `variables.tf`, `main.tf`, `outputs.tf`.
- `example.tfvars`: example inputs, no credentials.
- `.terraform.lock.hcl`: committed.

`.terraform/`, state, saved plans and real `*.tfvars` are gitignored.

```mermaid
flowchart LR
  PRE["preprocess"]
  TR["training<br/>model_handoff publish"]
  INF["ml_infer"]

  subgraph IMG["images bucket · private · encrypted · HTTPS only"]
    direction LR
    subgraph RAWP["raw/"]
      direction LR
      R1["S3 Standard<br/>day 0 to 7"] -- "day 7" --> R2["Glacier IR<br/>day 7 to 30"] -- "day 30" --> RX(["deleted"])
    end
    subgraph MSKP["masks/"]
      direction LR
      M1["S3 Standard<br/>day 0 to 30"] -- "day 30" --> MX(["deleted"])
    end
  end

  subgraph MOD["models bucket · private · encrypted · HTTPS only · versioned"]
    P1["published/version/<br/>model.json<br/>evaluation.json<br/>handoff.json<br/>kept forever"]
  end

  PRE --> R1
  PRE --> M1
  TR --> P1
  P1 -- "MODEL_PATH" --> INF

  classDef hot fill:#fde2c8,stroke:#d9822b,color:#000
  classDef cool fill:#d6e8fa,stroke:#3b7dd8,color:#000
  classDef gone fill:#f8d0d0,stroke:#c0392b,color:#000
  classDef keep fill:#d5f0d5,stroke:#2e8b57,color:#000
  class R1,M1 hot
  class R2 cool
  class RX,MX gone
  class P1 keep
```

Colours: orange = hot (S3 Standard), blue = cool (Glacier IR), red = deleted by lifecycle, green = kept (no expiration).

| Data | Resource and location | Lifecycle rule | Variables |
|---|---|---|---|
| Raw images | `aws_s3_bucket.images`, prefix `raw/` | `raw-images-hot-cool-expire`: S3 Standard until day 7, then `GLACIER_IR`, expired at day 30 | `raw_hot_days`, `raw_cool_storage_class`, `raw_retention_days` |
| Masks | `aws_s3_bucket.images`, prefix `masks/` | `masks-hot-expire`: S3 Standard, expired at day 30 | `mask_retention_days` |
| Model artifacts | `aws_s3_bucket.models`, prefix `published/` | None: a separate bucket, so no image rule can match it. Versioning is on | — |
| Both buckets (one set of resources per bucket, `.images` and `.models`) | `aws_s3_bucket_public_access_block` (all 4 flags), `aws_s3_bucket_ownership_controls` (`BucketOwnerEnforced`, no ACLs), `aws_s3_bucket_server_side_encryption_configuration` (SSE-S3), `aws_s3_bucket_policy` (deny non-HTTPS requests) | `abort-incomplete-uploads` after 1 day (images bucket only) | `force_destroy` |

**Outputs:** `images_bucket`, `models_bucket`, `raw_images_uri`, `masks_uri`, `models_uri` (`s3://…/published/`), `bucket_arns` (for IRSA policies) and `retention_summary`.

### Cool tier, minimum retention and lifecycle timing

- **Why `GLACIER_IR` and not Standard-IA:** S3 accepts a lifecycle transition to `STANDARD_IA` or `ONEZONE_IA` only after an object is **30 days** old. The worksheet's day-7 cool tier is therefore impossible with Standard-IA. `GLACIER_IR` (Glacier Instant Retrieval) accepts day 7 and still reads in milliseconds. 
- **Minimum storage duration:** Glacier Instant Retrieval bills each object for at least **90 days**. A raw image deleted at day 30 has spent 23 days there but is billed as if it had stayed 90.
  - With the worksheet rates (per GiB-month, 30-day month), the lifetime cost of 1 GiB of raw images is:
    - **staying hot for all 30 days:** 30/30 × $0.02 = **$0.0200**;
    - **hot 7 days, then Glacier IR billed for its 90-day minimum:** 7/30 × $0.02 + 90/30 × $0.01 = $0.0047 + $0.0300 = **$0.0347**.
    
    So with a 90-day minimum the cool tier costs about 1.7× more than staying hot.
  - The $1,123.05 per month saving from Task 4 holds only under the worksheet's assumption that there is no minimum duration.
  - Before applying, check dated AWS prices: whether the cool tier saves money depends on the real Standard: Glacier IR price ratio. If it doesn't, the fix is to keep raw images in S3 Standard until deletion by removing the `transition` block from the raw rule. Changing `raw_hot_days` alone does not help: any move to Glacier IR still pays the 90-day minimum. Retention and the delete date don't change.
- **Lifecycle timing:**
  - S3 counts object age from creation and rounds it to the next midnight UTC.
  - Transitions and expirations run asynchronously, so an object can be removed a day or more after its due date. Billing stops at the due date for expirations.
  - Each lifecycle transition is a billed request per object. At 500,000 raw images a day, that is 500,000 transition requests a day.
  - Objects smaller than 128 KiB are billed as 128 KiB in Glacier IR. That doesn't matter here: images are 10 MiB and masks 1 MiB.

### What expiration and cleanup delete

- **Lifecycle:** every object under `raw/` and `masks/` in the images bucket is deleted **permanently** at day 30. The bucket is unversioned, so there is no recovery. Anything that must be kept longer has to be copied to another prefix or bucket first. Nothing in the models bucket ever expires.
- **`terraform destroy`:** it removes both buckets, their policies and their rules. With `force_destroy = false` (the default), it refuses while a bucket still contains objects, so models cannot be wiped by accident. Old model versions stay until someone deletes them explicitly.

### Credentials, shared state and locking (production)

- **Credentials:** none in code or tfvars. Locally they come from `AWS_PROFILE` / IAM Identity Center (SSO). In CI, GitHub OIDC assumes an IAM role with short-lived credentials and no stored keys. The repository CI uses no credentials at all, because it only runs `fmt`/`init -backend=false`/`validate`.
- **Shared state:** an S3 backend in a separate, versioned, encrypted state bucket, with public access blocked and access limited to the Terraform role.
- **Locking:** a DynamoDB lock table for Terraform 1.8. Terraform 1.10+ can lock with `use_lockfile = true` in the S3 backend instead.
- **Plans:** `plan` on pull requests and `apply` on merge to `main`. Applies are serialized by the lock.

### Expected charges

The charges are those of Task 4 Calculation 1:
- storage per GiB-month in each class;
- PUT/GET requests: two PUTs per image (the raw image and its mask), so 1,000,000 PUTs a day, plus every read;
- lifecycle transition requests;
- Glacier IR retrieval per GiB when old raw images are re-read;
- the 90-day minimum-duration charge above.

Empty buckets cost close to nothing. `validate` doesn't estimate any of this. Real prices are not researched.

### Portability

The provider-specific parts are confined to `infra/`. The application sees only locations (the `*_uri` outputs and `MODEL_PATH`) and the open JSON model files. On another provider, the same interface maps to its object storage, private containers and lifecycle policy. Business code doesn't change. The prefixes (`raw/`, `masks/`, `published/<version>/`) and the retention variables stay the same.


### Decision 10: two buckets, with prefixes inside the images bucket

- **Why:** model retention is kept completely separate from short-lived image retention. No prefix typo in a lifecycle rule can expire a model. The models bucket can have its own versioning and IAM, for example training writes only `published/`. Raw images and masks share one bucket because they have the same owner and access pattern; they differ only in lifecycle, and prefix filters handle that.
- **Alternative:** three buckets (raw, masks, models), or one bucket with three prefixes. Three buckets give the cleanest per-bucket IAM and metrics. One bucket is the simplest, but then a model artifact is one wrong filter away from deletion.
- **Trade-off:** IAM and metrics for raw images vs masks must use prefix conditions instead of separate buckets. It's also two buckets to name, secure and destroy, not one.
