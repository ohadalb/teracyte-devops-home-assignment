# Evidence

## Task 1 — Containerize the workloads

Run from a clean state (containers, volume and built image removed). Long output is trimmed where marked `...`.

### 1. Clean state

~~~bash
$ docker compose --profile jobs down -v --rmi local --remove-orphans
~~~

~~~
 ...
 Image teracyte-analysis:local  Removed
 Volume devops-assignment-teracyte_app-data  Removed
 Network devops-assignment-teracyte_default  Removed
[exit=0]
~~~

### 2. Build

~~~bash
$ docker compose build
~~~

~~~
 ...
 naming to docker.io/library/teracyte-analysis:local done
[exit=0]
~~~

### 3. Start services

~~~bash
$ docker compose up -d --wait
~~~

~~~
 ...
 Container devops-assignment-teracyte-postgres-1  Healthy
 Container devops-assignment-teracyte-redis-1  Healthy
 Container devops-assignment-teracyte-mongo-1  Healthy
 Container devops-assignment-teracyte-api-1  Healthy
 Container devops-assignment-teracyte-worker-1  Healthy
[exit=0]
~~~

### 4. Generate fixtures

~~~bash
$ docker compose run --rm runner python -m scripts.generate_mock_data
~~~

~~~
{"image_ids": ["image-001", "image-002", "image-003", "image-004", "image-005"], "model_path": "data/model/model.weights", "width": 3072, "height": 2048}
[exit=0]
~~~

### 5. Run one analysis

~~~bash
$ docker compose run --rm runner python -m scripts.run_local --experiment-id demo-local
~~~

~~~
... (preprocess and ml_infer output per image)
{"experiment_id": "demo-local", "written": 5}
{"experiment_id": "demo-local", "image_count": 5, "status": "COMPLETED"}
[exit=0]
~~~

### 6. API returns the results

~~~bash
$ curl -s http://127.0.0.1:8000/experiments/demo-local/results
~~~

~~~
{"experiment_id":"demo-local","status":"COMPLETED","results":[{"image_id":"image-001","foreground_fraction":0.501758,"mean_intensity":191.511,"model_sha256":"70b292c8f995c6aa958263c61bbfd4a96a3334466f78b158f7f5015035cbf95f"},{"image_id":"image-002","foreground_fraction":0.501757,"mean_intensity":191.519,"model_sha256":"70b292c8f995c6aa958263c61bbfd4a96a3334466f78b158f7f5015035cbf95f"},{"image_id":"image-003","foreground_fraction":0.501764,"mean_intensity":191.473,"model_sha256":"70b292c8f995c6aa958263c61bbfd4a96a3334466f78b158f7f5015035cbf95f"},{"image_id":"image-004","foreground_fraction":0.501797,"mean_intensity":191.5,"model_sha256":"70b292c8f995c6aa958263c61bbfd4a96a3334466f78b158f7f5015035cbf95f"},{"image_id":"image-005","foreground_fraction":0.501712,"mean_intensity":191.498,"model_sha256":"70b292c8f995c6aa958263c61bbfd4a96a3334466f78b158f7f5015035cbf95f"}]}
[exit=0]
~~~

### 7. Queued Celery export produces a report

~~~bash
$ curl -s -X POST http://127.0.0.1:8000/experiments/demo-local/exports
~~~

~~~
{"task_id":"3d841250-c365-4e15-ac18-7c9cd2989220","status":"QUEUED"}
[exit=0]
~~~

~~~bash
$ docker compose exec -T worker cat /app/data/objects/reports/demo-local.json
~~~

~~~
{
  "experiment_id": "demo-local",
  "results": [
    {
      "image_id": "image-001",
      "foreground_fraction": 0.501758,
      "mean_intensity": 191.511,
      "model_sha256": "70b292c8f995c6aa958263c61bbfd4a96a3334466f78b158f7f5015035cbf95f"
    },
    {
      "image_id": "image-002",
      "foreground_fraction": 0.501757,
      "mean_intensity": 191.519,
      "model_sha256": "70b292c8f995c6aa958263c61bbfd4a96a3334466f78b158f7f5015035cbf95f"
    },
    {
      "image_id": "image-003",
      "foreground_fraction": 0.501764,
      "mean_intensity": 191.473,
      "model_sha256": "70b292c8f995c6aa958263c61bbfd4a96a3334466f78b158f7f5015035cbf95f"
    },
    {
      "image_id": "image-004",
      "foreground_fraction": 0.501797,
      "mean_intensity": 191.5,
      "model_sha256": "70b292c8f995c6aa958263c61bbfd4a96a3334466f78b158f7f5015035cbf95f"
    },
    {
      "image_id": "image-005",
      "foreground_fraction": 0.501712,
      "mean_intensity": 191.498,
      "model_sha256": "70b292c8f995c6aa958263c61bbfd4a96a3334466f78b158f7f5015035cbf95f"
    }
  ]
}
[exit=0]
~~~

### 8. Shutdown

~~~bash
$ docker compose down
~~~

~~~
 Container devops-assignment-teracyte-api-1  Removed
 Container devops-assignment-teracyte-worker-1  Removed
 Container devops-assignment-teracyte-postgres-1  Removed
 Container devops-assignment-teracyte-redis-1  Removed
 Container devops-assignment-teracyte-mongo-1  Removed
 Network devops-assignment-teracyte_default  Removed
[exit=0]
~~~

## Task 2 — Verify an experiment

The command runs the five-image analysis through `scripts/run_local.py` with a fresh experiment ID, then checks the PostgreSQL rows and the MongoDB status against an independently computed digest, with a 180 s monotonic timeout. It exits 0 when every check passes and 1 otherwise.

### 1. Successful run (five images, duration)

~~~bash
$ docker compose run --rm runner python -m tests.e2e_verify
~~~

~~~
 ...
experiment_id=e2e-20261206T150411Z expected_sha256=70b292c8f995c6aa958263c61bbfd4a96a3334466f78b158f7f5015035cbf95f source=computed from fixture data/model/model.weights
...
duration_seconds=11.84 limit=180
PASS postgres.row_count rows=5 expected=5
PASS postgres.image_ids image_ids=['image-001', 'image-002', 'image-003', 'image-004', 'image-005']
PASS postgres.model_sha256 all rows match expected
PASS mongo.status status=COMPLETED
PASS mongo.result_count result_count=5
RESULT: PASS
[exit=0]
~~~

### 2. Deliberate failure: wrong expected digest

~~~bash
$ docker compose run --rm runner python -m tests.e2e_verify --expected-sha256 0000000000000000000000000000000000000000000000000000000000000000
~~~

~~~
 ...
experiment_id=e2e-20261206T150430Z expected_sha256=0000000000000000000000000000000000000000000000000000000000000000 source=--expected-sha256
...
duration_seconds=11.88 limit=180
PASS postgres.row_count rows=5 expected=5
PASS postgres.image_ids image_ids=['image-001', 'image-002', 'image-003', 'image-004', 'image-005']
FAIL postgres.model_sha256 mismatched=[('image-001', '70b292c8f995c6aa958263c61bbfd4a96a3334466f78b158f7f5015035cbf95f'), …]
PASS mongo.status status=COMPLETED
PASS mongo.result_count result_count=5
RESULT: FAIL
[exit=1]
~~~

The `mismatched=` list is shortened: only the first entry is shown and `…` stands for the other four rows, which all mismatch.

## Task 3 — Model delivery and Dev support

The stack was started with `docker compose build` and `docker compose up -d --wait` (both exit 0). Commands run in the runner container from the repo root. Compose status lines (` Container … Running`) are replaced by ` ...`, and long JSON lines are trimmed where marked `...`.

### 1. Train and evaluate the candidate (benchmark)



~~~bash
$ docker compose run --rm runner python -m examples.model_lifecycle.train --output-dir data/model-lifecycle/candidate-v1
~~~

~~~
 ...
{"baseline_test_mse": 2.6468672472, "dataset": "synthetic-linear-v1", "seed": 2026, "test_mse": 0.000111415, "test_rows": 64, "train_rows": 128}
[exit=0]
~~~

The trained model's held-out MSE (0.000111) is far below the training-mean baseline (2.647) on the same 64 test rows.

### 2. Publish v1 through the gate (not selected)

~~~bash
$ docker compose run --rm runner python -m scripts.model_handoff publish --candidate-dir data/model-lifecycle/candidate-v1 --version v1
~~~

~~~
 ...
PUBLISHED v1 -> data/model-registry/v1 (not selected for production)
{
  "artifact": {
    "bytes": 175,
    "format": "toy-linear-v1",
    "path": "model.json",
    "sha256": "40bfe02753cb2b202f626f9d672dc49be7f780d7b17542cb9b8986604d48b10f"
  },
  "contract": {
    "feature_names": [
      "feature_a",
      "feature_b"
    ],
    "input": {
      "dtype": "float64",
      "shape": [
        "n",
        2
      ]
    },
    "output": {
      "dtype": "float64",
      "shape": [
        "n"
      ]
    }
  },
  "created_at": "2026-12-06T17:21:55+00:00",
  "dataset": {
    "name": "synthetic-linear-v1",
    "seed": 2026,
    "test_rows": 64,
    "train_rows": 128
  },
  "evaluation": {
    "baseline_test_mse": 2.6468672472,
    "report_path": "evaluation.json",
    "test_mse": 0.000111415
  },
  "gate": {
    "checks": [
      "format_contract",
      "consumer_contract",
      "test_mse_matches_recomputed",
      "test_mse_below_baseline",
      "test_mse_within_threshold"
    ],
    "max_test_mse": 0.001,
    "passed": true
  },
  "schema_version": 1,
  "status": "published",
  "version": "v1"
}
[exit=0]
~~~

### 3. Rejected handoff before acceptance

The candidate is gated with a stricter threshold (`--max-test-mse 0.00000001`) than its measured MSE, so the gate rejects it.

~~~bash
$ docker compose run --rm runner python -m scripts.model_handoff publish --candidate-dir data/model-lifecycle/candidate-v1 --version v2 --max-test-mse 0.00000001
~~~

~~~
REJECTED test_mse 0.000111415 exceeds max_test_mse 1e-08
[exit=1]
~~~

~~~bash
$ docker compose run --rm --entrypoint ls runner data/model-registry
~~~

~~~
v1
[exit=0]
~~~

v2 was not written: the registry holds only v1.

### 4. Load the artifact with the supplied helper

~~~bash
$ docker compose run --rm runner python -m scripts.model_handoff check --model-path data/model-registry/v1/model.json
~~~

~~~
{"feature_names": ["feature_a", "feature_b"], "format": "toy-linear-v1", "test_mse": 0.000111415}
[exit=0]
~~~

### 5. Select v1 (promotion)

~~~bash
$ docker compose run --rm runner python -m scripts.model_handoff promote --version v1
~~~

~~~
{
  "model_path": "data/model-registry/v1/model.json",
  "previous_version": null,
  "promoted_at": "2026-12-06T17:22:08+00:00",
  "sha256": "40bfe02753cb2b202f626f9d672dc49be7f780d7b17542cb9b8986604d48b10f",
  "version": "v1"
}
[exit=0]
~~~

~~~bash
$ docker compose run --rm runner python -m scripts.model_handoff show
~~~

~~~
MODEL_PATH=data/model-registry/v1/model.json
EXPECTED_MODEL_SHA256=40bfe02753cb2b202f626f9d672dc49be7f780d7b17542cb9b8986604d48b10f
[exit=0]
~~~

### 6. Pipeline consumes the selected version through configuration

The analysis runs with `MODEL_PATH` set in the environment. The image was not rebuilt. The expected digest comes from `show`.

~~~bash
$ docker compose run --rm -e MODEL_PATH=data/model-registry/v1/model.json runner python -m tests.e2e_verify --experiment-id model-v1 --expected-sha256 40bfe02753cb2b202f626f9d672dc49be7f780d7b17542cb9b8986604d48b10f
~~~

~~~
experiment_id=model-v1 expected_sha256=40bfe02753cb2b202f626f9d672dc49be7f780d7b17542cb9b8986604d48b10f source=--expected-sha256
...
duration_seconds=10.55 limit=180
PASS postgres.row_count rows=5 expected=5
PASS postgres.image_ids image_ids=['image-001', 'image-002', 'image-003', 'image-004', 'image-005']
PASS postgres.model_sha256 all rows match expected
PASS mongo.status status=COMPLETED
PASS mongo.result_count result_count=5
RESULT: PASS
[exit=0]
~~~

The per-image JSON lines emitted by `run_local` are trimmed to `...`.

~~~bash
$ curl -s http://127.0.0.1:8000/experiments/model-v1/results
~~~

~~~
{"experiment_id":"model-v1","status":"COMPLETED","results":[{"image_id":"image-001","foreground_fraction":0.501758,"mean_intensity":191.511,"model_sha256":"40bfe02753cb2b202f626f9d672dc49be7f780d7b17542cb9b8986604d48b10f"},...,{"image_id":"image-005","foreground_fraction":0.501712,"mean_intensity":191.498,"model_sha256":"40bfe02753cb2b202f626f9d672dc49be7f780d7b17542cb9b8986604d48b10f"}]}
[exit=0]
~~~

Entries image-002 to image-004 are trimmed to `...`. Each returned row carries the v1 digest.

The digest as stored in PostgreSQL (re-run of the same command on 2026-12-07, duration_seconds=27.02, RESULT: PASS, exit 0):

~~~bash
$ docker compose exec -T postgres psql -U starter -d experiments -c "SELECT image_id, model_sha256 FROM image_metrics WHERE experiment_id = 'model-v1' ORDER BY image_id;"
~~~

~~~
 image_id  |                           model_sha256
-----------+------------------------------------------------------------------
 image-001 | 40bfe02753cb2b202f626f9d672dc49be7f780d7b17542cb9b8986604d48b10f
 image-002 | 40bfe02753cb2b202f626f9d672dc49be7f780d7b17542cb9b8986604d48b10f
 image-003 | 40bfe02753cb2b202f626f9d672dc49be7f780d7b17542cb9b8986604d48b10f
 image-004 | 40bfe02753cb2b202f626f9d672dc49be7f780d7b17542cb9b8986604d48b10f
 image-005 | 40bfe02753cb2b202f626f9d672dc49be7f780d7b17542cb9b8986604d48b10f
(5 rows)
[exit=0]
~~~

### 7. CI workflows on GitHub Actions

Both workflows ran on push of commit `a6e7107` to `feat/task-3-model-delivery` (2026-12-07, `ubuntu-latest`). Results were read with `gh run view <id>` and `gh run view <id> --log`.

| Workflow | Run | Job | Result | Duration |
|---|---|---|---|---|
| ci-core-dev | [47815955224](https://github.com/ohadalb/teracyte-devops-home-assignment/actions/runs/47815955224) | Unit tests | success | 20 s |
| | | Build and compose E2E | success | 1 m 44 s |
| | | Terraform fmt, init (no backend) and validate | success (validation step skipped: no `infra/*.tf` yet) | 4 s |
| ci-data-ml | [47815955252](https://github.com/ohadalb/teracyte-devops-home-assignment/actions/runs/47815955252) | Train, gate, publish and run the candidate | success | 1 m 5 s |

**ci-core-dev → Unit tests → Run unit tests**

~~~
12 passed in 0.24s
~~~

**ci-core-dev → Build and compose E2E → Pipeline E2E with the default model**

~~~
experiment_id=e2e-20261207T120347Z expected_sha256=70b292c8f995c6aa958263c61bbfd4a96a3334466f78b158f7f5015035cbf95f source=computed from fixture /app/data/model/model.weights
duration_seconds=11.49 limit=180
PASS postgres.row_count rows=5 expected=5
PASS postgres.image_ids image_ids=['image-001', 'image-002', 'image-003', 'image-004', 'image-005']
PASS postgres.model_sha256 all rows match expected
PASS mongo.status status=COMPLETED
PASS mongo.result_count result_count=5
RESULT: PASS
~~~

**ci-core-dev → Build and compose E2E → Model-consumer compatibility (static Dev fixture, no training)**

~~~
{"feature_names": ["feature_a", "feature_b"], "format": "toy-linear-v1", "test_mse": 0.0001113656}
experiment_id=e2e-20261207T120408Z expected_sha256=67e2f80cd6c3fc14db93e50b5ce3b4896ba622a4d84f5c0d003ca740ad7b8330 source=computed from fixture /fixtures/model.json
duration_seconds=11.51 limit=180
PASS postgres.row_count rows=5 expected=5
PASS postgres.image_ids image_ids=['image-001', 'image-002', 'image-003', 'image-004', 'image-005']
PASS postgres.model_sha256 all rows match expected
PASS mongo.status status=COMPLETED
PASS mongo.result_count result_count=5
RESULT: PASS
~~~

Artifact uploaded: `core-dev-logs`.

**ci-data-ml → candidate** (`CANDIDATE_DIR=data/ci/candidate`, `REGISTRY=data/ci/model-registry`, `VERSION=candidate-ci`)

~~~
# Model lifecycle and handoff unit tests
9 passed in 0.17s

# Train and evaluate the candidate
{"baseline_test_mse": 2.6468672472, "dataset": "synthetic-linear-v1", "seed": 2026, "test_mse": 0.000111415, "test_rows": 64, "train_rows": 128}

# Publish through the gate (no selection)
PUBLISHED candidate-ci -> data/ci/model-registry/candidate-ci (not selected for production)

# Load the published artifact with the supplied helper (demonstration)
{"feature_names": ["feature_a", "feature_b"], "format": "toy-linear-v1", "test_mse": 0.000111415}

# Start only the databases (no app image is built)
postgres, mongo, redis Healthy

# Analysis pipeline with the candidate via MODEL_PATH
experiment_id=e2e-20261207T120312Z expected_sha256=40bfe02753cb2b202f626f9d672dc49be7f780d7b17542cb9b8986604d48b10f source=--expected-sha256
duration_seconds=6.40 limit=180
PASS postgres.row_count rows=5 expected=5
PASS postgres.image_ids image_ids=['image-001', 'image-002', 'image-003', 'image-004', 'image-005']
PASS postgres.model_sha256 all rows match expected
PASS mongo.status status=COMPLETED
PASS mongo.result_count result_count=5
RESULT: PASS
~~~

Artifact uploaded: `candidate-registry-and-logs` (`model.json`, `evaluation.json`, `handoff.json` and logs). The workflow has no `promote` step, so the candidate is published but not selected for production.

### Workflow ownership

Derived from the `paths:` filters in `.github/workflows/ci-core-dev.yml` and `ci-data-ml.yml`.

| Change | Workflow | Job(s) |
|---|---|---|
| API or Celery (`services/**`) | ci-core-dev | unit-tests, compose-e2e |
| Production analysis steps (`pipelines/**`) | ci-core-dev | compose-e2e (pipeline E2E, plus model-consumer check against the static fixture `tests/fixtures/consumer-model/model.json`; no training) |
| Terraform (`infra/**`) | ci-core-dev | terraform, via the composite action `.github/actions/terraform-validate` (`fmt -check`, `init -backend=false`, `validate`; runs since Task 5 added `infra/*.tf`) |
| Notebook, training or evaluation (`examples/model_lifecycle/**`) | ci-data-ml | candidate |
| Model-only candidate | ci-data-ml | candidate (publish and consumer check, no promote, no image build); started manually with `workflow_dispatch`, since model artifacts live in gitignored `data/` |
| Shared: `scripts/run_local.py`, `tests/e2e_verify.py`, `requirements*.txt`, `compose.yaml`, `scripts/model_handoff.py` | both | ci-core-dev unit-tests and compose-e2e; ci-data-ml candidate |


## Task 5 — Storage with Terraform

Run from `infra/` with Terraform v1.8.2 on Windows (Git Bash). `init` downloaded the AWS provider from the public registry (network access was available). No AWS credentials were used. `plan` and `apply` were not run.

### 1. Formatting

~~~bash
$ terraform fmt -check -recursive
~~~

~~~
[exit=0]
~~~

### 2. Initialization without a backend

~~~bash
$ terraform init -backend=false
~~~

~~~
Initializing provider plugins...
- Reusing previous version of hashicorp/aws from the dependency lock file
- Installing hashicorp/aws v5.100.0...
- Installed hashicorp/aws v5.100.0 (signed by HashiCorp)

Terraform has been successfully initialized!
...
[exit=0]
~~~

### 3. Validation

~~~bash
$ terraform validate
~~~

~~~
Success! The configuration is valid.
[exit=0]
~~~

### 4. Dev CI on GitHub Actions

`ci-core-dev` ran on commit `aa9ce22`, triggered by the `infra/**` path filter. `ci-data-ml` did not run, as expected, because no model paths changed. The Terraform job ran the composite action `.github/actions/terraform-validate`; before Task 5 its validation step was always skipped.

| Run | Event | Terraform job | Unit tests | Build and compose E2E |
|---|---|---|---|---|
| [47904842741](https://github.com/ohadalb/teracyte-devops-home-assignment/actions/runs/47904842741) | `pull_request` on `feat/task-5-terraform-storage` | success (21 s) | success | success |
| [47905041727](https://github.com/ohadalb/teracyte-devops-home-assignment/actions/runs/47905041727) | `push` to `main` after merging PR #5 | success (18 s) | success | success |

**ci-core-dev → Terraform fmt, init (no backend) and validate → Terraform validation** (run 47904842741, colour codes removed)

~~~
Run terraform fmt -check -recursive
Run terraform init -backend=false -input=false
- Installed hashicorp/aws v5.100.0 (signed by HashiCorp)
Terraform has been successfully initialized!
Run terraform validate
Success! The configuration is valid.
~~~

Job summary written by the action:

| Step | Outcome |
|---|---|
| fmt -check -recursive | success |
| init -backend=false | success |
| validate | success |

On the Linux runner, `init` installed the provider using the committed `.terraform.lock.hcl` (with its `linux_amd64` hashes). No cloud credentials were configured, and the job ran no `plan` or `apply`.

### Example inputs (`infra/example.tfvars`)

~~~hcl
aws_region             = "eu-central-1"
name_prefix            = "teracyte-lab-example"
environment            = "dev"
raw_hot_days           = 7
raw_cool_storage_class = "GLACIER_IR"
raw_retention_days     = 30
mask_retention_days    = 30
force_destroy          = false
~~~

