"""End-to-end verification: run the analysis, then check results in PostgreSQL and MongoDB.

Run in the runner container:  docker compose run --rm runner python -m tests.e2e_verify
Exit status: 0 when every check passes, 1 otherwise (analysis failure, timeout or wrong results).
"""

import argparse
import contextlib
import hashlib
import json
import os
import signal
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import psycopg
from pymongo import MongoClient

from scripts.generate_mock_data import generate_data


ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"
POSTGRES_EXPECTED_ROWS = 5  # the fixture generates 5 images, so the metrics table should have 5 rows
EXPECTED_IMAGE_IDS = [f"image-{number:03d}" for number in range(1, 6)]
DEFAULT_POSTGRES_URL = "postgresql://starter:starter@localhost:15432/experiments"
DEFAULT_MONGO_URL = "mongodb://localhost:27018"


# Compute the SHA256 digest of a file in a memory-efficient way, reading it in 1MB blocks.
def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def report(name: str, ok: bool, detail: str = "") -> bool:
    print(f"{'PASS' if ok else 'FAIL'} {name}" + (f" {detail}" if detail else ""), flush=True)
    return ok


def kill_tree(proc: subprocess.Popen) -> None:
    # run_local starts one subprocess per step, so the whole process tree must die, not only the child.
    if os.name == "nt":
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True)
        with contextlib.suppress(OSError):
            proc.kill()
    else:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(proc.pid, signal.SIGKILL)
    proc.wait()


def run_pipeline(experiment_id: str, timeout: float) -> tuple[int | None, float]:
    """Return (returncode, elapsed); returncode is None when the timeout expired."""
    # On Windows, start_new_session is not supported, so the child process tree cannot be killed on timeout.
    extra = {} if os.name == "nt" else {"start_new_session": True}
    command = [sys.executable, "-m", "scripts.run_local", "--experiment-id", experiment_id]
    started = time.monotonic()
    proc = subprocess.Popen(command, cwd=ROOT, **extra)
    try:
        returncode = proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        # The child process tree is still running, so kill it and return None to indicate the timeout.
        kill_tree(proc)
        return None, time.monotonic() - started
    return returncode, time.monotonic() - started


def check_postgres(experiment_id: str, expected_sha256: str) -> bool:
    try:
        with psycopg.connect(os.getenv("POSTGRES_URL", DEFAULT_POSTGRES_URL)) as connection:
            rows = connection.execute(
                "SELECT image_id, model_sha256 FROM image_metrics WHERE experiment_id = %s ORDER BY image_id",
                (experiment_id,),
            ).fetchall()
    except Exception as exc:  # report and fail instead of crashing with a traceback
        return report("postgres.query", False, f"error={exc!r}")
    image_ids = []
    for image_id, _ in rows:
        image_ids.append(image_id)

    # Check that the number of rows and the image_ids match the expected values.
    ok = report("postgres.row_count", len(rows) == POSTGRES_EXPECTED_ROWS, f"rows={len(rows)} expected={POSTGRES_EXPECTED_ROWS}")
    ok &= report("postgres.image_ids", image_ids == EXPECTED_IMAGE_IDS, f"image_ids={image_ids}")
    # Check that the model_sha256 column matches the expected digest for every row.
    wrong = [(image_id, sha) for image_id, sha in rows if sha != expected_sha256]
    ok &= report("postgres.model_sha256", not wrong, f"mismatched={wrong}" if wrong else "all rows match expected")
    return ok


def check_mongo(experiment_id: str) -> bool:
    try:
        with MongoClient(os.getenv("MONGO_URL", DEFAULT_MONGO_URL), serverSelectionTimeoutMS=5000) as client:
            doc = client["experiments"]["experiments"].find_one({"_id": experiment_id}) or {}
    except Exception as exc:
        return report("mongo.query", False, f"error={exc!r}")
    ok = report("mongo.status", doc.get("status") == "COMPLETED", f"status={doc.get('status')}")
    ok &= report("mongo.result_count", doc.get("result_count") == 5, f"result_count={doc.get('result_count')}")
    return ok


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the analysis and verify results in PostgreSQL and MongoDB")
    parser.add_argument("--experiment-id", default=f"e2e-{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}",
                        help="fresh by default so stale results cannot satisfy the checks")
    parser.add_argument("--expected-sha256", help="expected model digest (or env EXPECTED_MODEL_SHA256)")
    parser.add_argument("--timeout-seconds", type=float, default=180)
    args = parser.parse_args()
    if args.timeout_seconds <= 0:
        parser.error("--timeout-seconds must be positive")

    # Fixtures are prepared before the timer starts.
    manifest_path = DATA_DIR / "manifest.json"
    if not manifest_path.exists():
        generate_data(DATA_DIR)
    manifest = json.loads(manifest_path.read_text())
    # Same resolution as run_local: MODEL_PATH if set, else the manifest model; relative paths resolve from the repo root.
    model_path = ROOT / (os.getenv("MODEL_PATH") or manifest["model_path"])

    # The expected digest comes from outside the run: CLI, env, or the fixture file before execution.
    if args.expected_sha256:
        expected, source = args.expected_sha256, "--expected-sha256"
    elif os.getenv("EXPECTED_MODEL_SHA256"):
        expected, source = os.environ["EXPECTED_MODEL_SHA256"], "env EXPECTED_MODEL_SHA256"
    else:
        expected, source = sha256_file(model_path), f"computed from fixture {model_path}"
    expected = expected.strip().lower()
    print(f"experiment_id={args.experiment_id} expected_sha256={expected} source={source}", flush=True)

    # Run the pipeline and measure its execution time.
    returncode, elapsed = run_pipeline(args.experiment_id, args.timeout_seconds)
    limit = f"{args.timeout_seconds:g}"
    print(f"duration_seconds={elapsed:.2f} limit={limit}", flush=True)
    if returncode is None:
        print(f"FAIL timeout (pipeline exceeded {limit}s; child process tree killed)", flush=True)
        print("RESULT: FAIL")
        return 1
    if returncode != 0:
        print(f"FAIL analysis (scripts.run_local exited {returncode})", flush=True)
        print("RESULT: FAIL")
        return 1

    ok = check_postgres(args.experiment_id, expected)
    ok &= check_mongo(args.experiment_id)
    print(f"RESULT: {'PASS' if ok else 'FAIL'}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
