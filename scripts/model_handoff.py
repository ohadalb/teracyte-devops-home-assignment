"""Local model handoff: gate and publish a Data/ML candidate, promote it, and show the selection.

Run from the repo root on the host venv, or in the runner container (same commands):
  python -m scripts.model_handoff publish --candidate-dir data/model-lifecycle/candidate-v1 --version v1
  python -m scripts.model_handoff check --model-path data/model-registry/v1/model.json
  python -m scripts.model_handoff promote --version v1
  python -m scripts.model_handoff show

Publication never selects a model; only promote writes production.json.
Rollback is promote with an older version. Exit status: 0 on success, 1 when a gate or digest check rejects.
"""

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

from examples.model_lifecycle.train import evaluate, load_model, make_dataset, predict


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_REGISTRY = ROOT / "data" / "model-registry"
DEFAULT_MAX_TEST_MSE = 0.001
VERSION_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


class Rejected(Exception):
    """A gate or digest check failed. Printed as `REJECTED <reason>`; nothing is written."""


def resolve(path: Path) -> Path:
    """Relative paths resolve from the repo root, as in run_local and e2e_verify."""
    return path if path.is_absolute() else ROOT / path


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def selection_path(path: Path) -> str:
    """Relative to the repo root when possible, so one string works on the host and in the container."""
    try:
        return path.resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return path.resolve().as_posix()


def verify_model(model_path: Path) -> tuple[dict, float]:
    """Format/feature contract, consumer contract, and the held-out MSE recomputed with the supplied helpers."""
    try:
        model = load_model(model_path)
    except (OSError, ValueError) as exc:
        raise Rejected(f"format/feature contract failed for {model_path}: {exc}") from exc
    _, _, test_x, test_y = make_dataset()
    predictions = predict(model, test_x)
    if predictions.shape != (len(test_x),):
        raise Rejected(f"consumer contract failed: predict on shape {test_x.shape} returned {predictions.shape}")
    return model, evaluate(model, test_x, test_y)



# Publish a candidate model to the registry, after verifying it meets the required criteria.
def publish(candidate_dir: Path, version: str, registry: Path, max_test_mse: float) -> dict:
    if not VERSION_PATTERN.match(version):
        raise Rejected(f"invalid version {version!r}; use letters, digits, '.', '_' or '-'")
    # Build the target path for this version in the registry, and check that it doesn't already exist.
    target = registry / version
    if target.exists():
        raise Rejected(f"version {version} already exists in {registry}; refusing to overwrite")
    model_src = candidate_dir / "model.json"
    evaluation_src = candidate_dir / "evaluation.json"
    # Check that the candidate directory contains both required files.
    for required in (model_src, evaluation_src):
        if not required.is_file():
            raise Rejected(f"candidate is missing {required}")

    # Gate: nothing is written to the registry until every check below passes.
    # Verify the model format, feature names, and recompute the MSE on the held-out test set with train.py helpers.
    model, recomputed_mse = verify_model(model_src)
    try:
        report = json.loads(evaluation_src.read_text())
    except ValueError as exc:
        raise Rejected(f"invalid evaluation.json: {exc}") from exc
    test_mse, baseline = report.get("test_mse"), report.get("baseline_test_mse")
    # Check that the evaluation.json contains numeric test_mse and baseline_test_mse, and that the test_mse is below the baseline and within the max_test_mse threshold.
    if not isinstance(test_mse, (int, float)) or not isinstance(baseline, (int, float)):
        raise Rejected("evaluation.json must contain numeric test_mse and baseline_test_mse")
    # Check that the recomputed MSE matches the reported test_mse within a small tolerance, and that the test_mse is below the baseline and within the max_test_mse threshold.
    # 1E-9 is a small tolerance to account for floating-point rounding errors in the evaluation.
    if abs(test_mse - recomputed_mse) >  1e-9:
        raise Rejected(f"evaluation.json test_mse {test_mse} does not match recomputed {recomputed_mse}")
    # baseline_test_mse is the MSE of a trivial model that predicts the mean of the training targets; test_mse must be below this baseline to be considered a valid model.
    if not test_mse < baseline:
        raise Rejected(f"test_mse {test_mse} is not below baseline_test_mse {baseline}")
    # max_test_mse is a threshold for the maximum acceptable test MSE; if the test MSE exceeds this threshold, the model is rejected.
    if not test_mse <= max_test_mse:
        raise Rejected(f"test_mse {test_mse} exceeds max_test_mse {max_test_mse}")

    digest = sha256_file(model_src)
    registry.mkdir(parents=True, exist_ok=True)
    try:
        target.mkdir()  # fails if another publish already created this version
    except FileExistsError as exc:
        raise Rejected(f"version {version} already exists in {registry}; refusing to overwrite") from exc
    shutil.copyfile(model_src, target / "model.json")
    shutil.copyfile(evaluation_src, target / "evaluation.json")
    # Build the handoff.json with metadata about the model, dataset, evaluation, and gate checks.
    handoff = {
        "schema_version": 1,
        "version": version,
        "status": "published",
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "artifact": {"path": "model.json", "sha256": digest, "format": model["format"],
                     "bytes": (target / "model.json").stat().st_size},
        "contract": {
            "feature_names": model["feature_names"],
            "input": {"shape": ["n", len(model["feature_names"])], "dtype": "float64"},
            "output": {"shape": ["n"], "dtype": "float64"},
        },
        "dataset": {"name": report.get("dataset"), "seed": report.get("seed"),
                    "train_rows": report.get("train_rows"), "test_rows": report.get("test_rows")},
        "evaluation": {"report_path": "evaluation.json", "test_mse": test_mse, "baseline_test_mse": baseline},
        "gate": {"max_test_mse": max_test_mse, "passed": True,
                 "checks": ["format_contract", "consumer_contract", "test_mse_matches_recomputed",
                            "test_mse_below_baseline", "test_mse_within_threshold"]},
    }
    (target / "handoff.json").write_text(json.dumps(handoff, indent=2, sort_keys=True) + "\n")
    return handoff


def read_production(registry: Path) -> dict | None:
    path = registry / "production.json"
    return json.loads(path.read_text()) if path.is_file() else None

# Promote a published version to production, after verifying the digest and writing production.json.
def promote(version: str, registry: Path) -> dict:
    handoff_path = registry / version / "handoff.json"
    if not handoff_path.is_file():
        raise Rejected(f"no handoff.json for version {version} in {registry}")
    handoff = json.loads(handoff_path.read_text())
    if handoff.get("status") != "published":
        raise Rejected(f"version {version} has status {handoff.get('status')!r}, expected 'published'")
    artifact = registry / version / handoff["artifact"]["path"]
    if not artifact.is_file():
        raise Rejected(f"artifact missing: {artifact}")
    # Verify the digest of the artifact matches the expected digest in handoff.json.
    expected, actual = handoff["artifact"]["sha256"], sha256_file(artifact)
    if actual != expected:
        raise Rejected(f"digest mismatch for {version}: handoff sha256={expected} artifact sha256={actual}")
    previous = read_production(registry)
    selection = {
        "version": version,
        "model_path": selection_path(artifact),
        "sha256": expected,
        "promoted_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "previous_version": previous["version"] if previous else None,
    }
    tmp = registry / "production.json.tmp"
    tmp.write_text(json.dumps(selection, indent=2, sort_keys=True) + "\n")
    os.replace(tmp, registry / "production.json")
    return selection

# Show the current production selection, or raise if none exists.
def show(registry: Path) -> str:
    selection = read_production(registry)
    if selection is None:
        raise Rejected(f"no production selection in {registry}; run promote first")
    return f"MODEL_PATH={selection['model_path']}\nEXPECTED_MODEL_SHA256={selection['sha256']}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Publish, promote and show toy-model handoffs")
    commands = parser.add_subparsers(dest="command", required=True)

    publish_cmd = commands.add_parser("publish", help="gate a candidate and copy it into the registry (no selection)")
    publish_cmd.add_argument("--candidate-dir", type=Path, required=True, help="directory containing model.json and evaluation.json")
    publish_cmd.add_argument("--version", required=True)
    publish_cmd.add_argument("--registry", type=Path, default=DEFAULT_REGISTRY, help="directory containing versioned subdirectories; will be created if missing")
    publish_cmd.add_argument("--max-test-mse", type=float, default=DEFAULT_MAX_TEST_MSE)

    check_cmd = commands.add_parser("check", help="consumer contract and recomputed MSE for one model.json")
    check_cmd.add_argument("--model-path", type=Path, required=True)

    promote_cmd = commands.add_parser("promote", help="verify the digest and select a published version")
    promote_cmd.add_argument("--version", required=True)
    promote_cmd.add_argument("--registry", type=Path, default=DEFAULT_REGISTRY)

    show_cmd = commands.add_parser("show", help="print MODEL_PATH and EXPECTED_MODEL_SHA256 for compose/.env")
    show_cmd.add_argument("--registry", type=Path, default=DEFAULT_REGISTRY)

    args = parser.parse_args(argv)
    try:
        # The `publish` command gates a candidate model and copies it into the registry, without selecting it for production. It checks the model format, feature names, and recomputes the MSE on the held-out test set using the helpers from train.py. If all checks pass, it writes handoff.json to the registry.
        if args.command == "publish":
            registry = resolve(args.registry)
            handoff = publish(resolve(args.candidate_dir), args.version, registry, args.max_test_mse)
            print(f"PUBLISHED {args.version} -> {selection_path(registry / args.version)} (not selected for production)")
            print(json.dumps(handoff, indent=2, sort_keys=True))
        # The `check` command verifies the model format, feature names, and recomputes the MSE on the held-out test set using the helpers from train.py. It prints the model format, feature names, and the recomputed test MSE.
        elif args.command == "check":
            model, test_mse = verify_model(resolve(args.model_path))
            print(json.dumps({"format": model["format"], "feature_names": model["feature_names"],
                              "test_mse": test_mse}, sort_keys=True))
        # The `promote` command verifies the digest of the published version and writes production.json to select it for production.
        elif args.command == "promote":
            selection = promote(args.version, resolve(args.registry))
            print(json.dumps(selection, indent=2, sort_keys=True))
        # The `show` command prints the current production selection, including the model path and expected SHA256 digest.
        elif args.command == "show":
            print(show(resolve(args.registry)))
    except Rejected as exc:
        print(f"REJECTED {exc}", flush=True)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
