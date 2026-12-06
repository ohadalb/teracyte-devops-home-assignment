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

