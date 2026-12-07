import json

from examples.model_lifecycle.train import run_experiment
from scripts.model_handoff import main


def make_candidate(tmp_path):
    candidate = tmp_path / "candidate"
    run_experiment(candidate)
    return candidate

# The following tests verify the behavior of the `publish` and `promote` commands in the model handoff script. They ensure that candidates can be published, that failed thresholds are rejected, that overwriting versions is prevented, and that tampered artifacts are detected.
def test_publish_accepts_passing_candidate_without_selecting_it(tmp_path, capsys):
    candidate, registry = make_candidate(tmp_path), tmp_path / "registry"
    assert main(["publish", "--candidate-dir", str(candidate), "--version", "v1", "--registry", str(registry)]) == 0
    handoff = json.loads((registry / "v1" / "handoff.json").read_text())
    assert handoff["status"] == "published"
    assert handoff["artifact"]["path"] == "model.json"
    assert handoff["contract"]["output"]["shape"] == ["n"]
    assert handoff["gate"]["max_test_mse"] == 0.001
    assert (registry / "v1" / "evaluation.json").is_file()
    assert not (registry / "production.json").exists()

# The following test checks that if a candidate model fails the specified maximum test MSE threshold, the publish command rejects it and does not write any files to the registry.
def test_publish_rejects_failed_threshold_and_writes_nothing(tmp_path, capsys):
    candidate, registry = make_candidate(tmp_path), tmp_path / "registry"
    code = main(["publish", "--candidate-dir", str(candidate), "--version", "strict", "--registry", str(registry),
                 "--max-test-mse", "0.00000001"])
    assert code == 1
    assert "REJECTED" in capsys.readouterr().out
    assert not registry.exists()

# The following test ensures that attempting to publish a candidate model with a version that already exists in the registry is refused, and an appropriate message is printed.
def test_publish_refuses_to_overwrite_a_version(tmp_path, capsys):
    candidate, registry = make_candidate(tmp_path), tmp_path / "registry"
    assert main(["publish", "--candidate-dir", str(candidate), "--version", "v1", "--registry", str(registry)]) == 0
    assert main(["publish", "--candidate-dir", str(candidate), "--version", "v1", "--registry", str(registry)]) == 1
    assert "refusing to overwrite" in capsys.readouterr().out

# The following test checks that if the evaluation report of a candidate model is tampered with (e.g., the test MSE is artificially lowered), the publish command detects the mismatch and rejects the candidate, leaving the registry unchanged.
def test_publish_rejects_inflated_evaluation_claim(tmp_path, capsys):
    candidate, registry = make_candidate(tmp_path), tmp_path / "registry"
    report = json.loads((candidate / "evaluation.json").read_text())
    report["test_mse"] = report["test_mse"] / 10
    (candidate / "evaluation.json").write_text(json.dumps(report))
    assert main(["publish", "--candidate-dir", str(candidate), "--version", "v1", "--registry", str(registry)]) == 1
    assert "does not match recomputed" in capsys.readouterr().out
    assert not registry.exists()

# The following test verifies that if a published model artifact is tampered with (e.g., by appending extra whitespace), the promote command detects the digest mismatch and rejects the promotion, leaving the production selection unchanged.
def test_promote_rejects_tampered_artifact_and_show_reports_selection(tmp_path, capsys):
    candidate, registry = make_candidate(tmp_path), tmp_path / "registry"
    main(["publish", "--candidate-dir", str(candidate), "--version", "v1", "--registry", str(registry)])
    model = registry / "v1" / "model.json"
    model.write_text(model.read_text() + " ")
    assert main(["promote", "--version", "v1", "--registry", str(registry)]) == 1
    assert "digest mismatch" in capsys.readouterr().out
    assert not (registry / "production.json").exists()
    assert main(["show", "--registry", str(registry)]) == 1

# The following test checks that when promoting multiple versions, the previous version is recorded in production.json to allow for rollback. It also verifies that rolling back to a previous version updates the previous_version field accordingly.
def test_promote_records_previous_version_for_rollback(tmp_path, capsys):
    candidate, registry = make_candidate(tmp_path), tmp_path / "registry"
    main(["publish", "--candidate-dir", str(candidate), "--version", "v1", "--registry", str(registry)])
    main(["publish", "--candidate-dir", str(candidate), "--version", "v2", "--registry", str(registry)])
    assert main(["promote", "--version", "v1", "--registry", str(registry)]) == 0
    assert main(["promote", "--version", "v2", "--registry", str(registry)]) == 0
    production = json.loads((registry / "production.json").read_text())
    assert production["version"] == "v2" and production["previous_version"] == "v1"
    assert main(["promote", "--version", "v1", "--registry", str(registry)]) == 0  # rollback
    assert json.loads((registry / "production.json").read_text())["previous_version"] == "v2"
    capsys.readouterr()
    assert main(["show", "--registry", str(registry)]) == 0
    assert "EXPECTED_MODEL_SHA256=" in capsys.readouterr().out
