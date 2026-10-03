"""Verify recorded inference improvements without loading a model or using a DB."""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal
import hashlib
import importlib.util
import json
import math
from pathlib import Path
import random
import re
import statistics

import pytest

from app import benchmark_data
from app.services.local_mlx_chat import LocalMLXChatProvider


ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "app/static/data/benchmarks"
FIXTURES = ROOT / "scripts/fixtures"
PROFILE = FIXTURES / "improvement-profile.json"
DEVELOPMENT = DATA / "improvement-development.json"
FILES = tuple(f"improvement-{condition}-{split}.json"
              for split in ("regression", "holdout")
              for condition in ("baseline", "improved"))
ORIGINAL_HASHES = {
    "scripts/fixtures/gsm8k-32.json": "de576210ebe49943ee628a52f0321e1faf7e20d9fb925193ff8e6dfa5a1506c1",
    "app/static/data/benchmarks/model-qwen3-4b.json": "50ef467e3d0286cd66ffaeb67fc0ec9601fd8fe796feb1e223fe5d81fb5b51d0",
    "app/static/data/benchmarks/model-qwen3-1-7b.json": "2b77769a44ddd4cacac1ce182260f115a60b1e44d62242ec66f3e5a4c36feb53",
}


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def moment(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def strict_number(output):
    """Independent reproduction of the original published answer contract."""
    if "####" not in output:
        return None
    literal = output.rpartition("####")[2].strip()
    if not re.fullmatch(r"[+-]?(?:[0-9]+(?:,[0-9]{3})*(?:\.[0-9]*)?|\.[0-9]+)", literal):
        return None
    value = Decimal(literal.replace(",", ""))
    return value if value.is_finite() else None


def assert_quality(quality):
    samples = quality["samples"]
    count = len(samples)
    assert quality["sampleCount"] == count
    correct = malformed = mismatches = errors = 0
    for sample in samples:
        parsed = strict_number(sample["output"])
        assert (sample["parsedFinal"] is None) == (parsed is None)
        if parsed is not None:
            assert Decimal(sample["parsedFinal"]) == parsed
        expected = sample["error"] is None and parsed is not None and parsed == Decimal(sample["expectedFinal"])
        assert sample["correct"] is expected
        correct += expected
        errors += sample["error"] is not None
        malformed += sample["error"] is None and parsed is None
        mismatches += sample["error"] is None and parsed is not None and not expected
        assert sample["latencyMs"] > 0 and math.isfinite(sample["latencyMs"])
        assert re.fullmatch(r"[0-9a-f]{64}", sample["renderedPromptSha256"])
        assert sample["renderedPromptTokenCount"] > 0
        assert sample["outputTokens"] >= 0
    assert quality["correct"] == correct
    assert quality["accuracyPercent"] == round(correct / count * 100, 2)
    assert quality["malformedFinalCount"] == malformed
    assert quality["numericMismatchCount"] == mismatches
    assert quality["generationErrorCount"] == errors
    assert quality["possiblyTruncatedCount"] == sum(row["possiblyTruncated"] is True for row in samples)
    assert correct + malformed + mismatches + errors == count
    z = statistics.NormalDist().inv_cdf(.975)
    p = correct / count
    divisor = 1 + z * z / count
    center = (p + z * z / (2 * count)) / divisor
    radius = z * math.sqrt(p * (1 - p) / count + z * z / (4 * count * count)) / divisor
    assert quality["ci95"] == {
        "low": round(max(0, center - radius) * 100, 2),
        "high": round(min(1, center + radius) * 100, 2),
    }
    times = sorted(row["latencyMs"] for row in samples if row["error"] is None)
    expected_summary = {
        "medianMs": statistics.median(times),
        "p95Ms": times[math.ceil(.95 * len(times)) - 1],
        "minMs": times[0], "maxMs": times[-1], "stddevMs": statistics.pstdev(times),
    }
    for key, expected in expected_summary.items():
        assert quality["latencySummary"][key] == pytest.approx(round(expected, 3), abs=.001)


@pytest.fixture(autouse=True)
def prohibit_inference(monkeypatch):
    def forbidden(*_args, **_kwargs):
        pytest.fail("Reading saved improvement evidence must never execute inference.")

    for name in ("_runtime_for", "generate", "stream"):
        monkeypatch.setattr(LocalMLXChatProvider, name, forbidden)


@pytest.fixture
def reports():
    return [read(DATA / filename) for filename in FILES]


@pytest.fixture
def copied_reports(tmp_path, monkeypatch, reports):
    for filename, report in zip(FILES, reports):
        (tmp_path / filename).write_text(json.dumps(report), encoding="utf-8")
    monkeypatch.setattr(benchmark_data, "DATA_DIR", tmp_path)
    return tmp_path


def test_original_evidence_is_byte_for_byte_preserved():
    frozen = read(PROFILE)
    assert frozen["immutableEvidenceSha256"] == ORIGINAL_HASHES
    assert {name: sha(ROOT / name) for name in ORIGINAL_HASHES} == ORIGINAL_HASHES


def test_profile_selection_is_frozen_on_independent_development_questions():
    frozen = read(PROFILE)
    dev = read(DEVELOPMENT)
    probes = read(FIXTURES / "improvement-development-8.json")
    assert dev["status"] == "completed"
    assert frozen["developmentEvidenceSha256"] == sha(DEVELOPMENT)
    assert moment(dev["completedAt"]) <= moment(frozen["frozenAt"])
    selected = next(result for result in dev["profiles"] if result["profile"] == frozen["profile"])
    assert selected["quality"]["correct"] == frozen["developmentCorrect"]
    assert selected["quality"]["malformedFinalCount"] == frozen["developmentFormatFailures"]
    assert frozen["developmentCorrect"] == max(row["quality"]["correct"] for row in dev["profiles"])
    assert probes["sampleCount"] == 8
    development_questions = {row["question"] for row in probes["samples"]}
    for fixture in ("gsm8k-32.json", "gsm8k-holdout-32-seed2731.json"):
        assert development_questions.isdisjoint(row["question"] for row in read(FIXTURES / fixture)["samples"])
    assert "weights unchanged" in frozen["intervention"]
    for candidate in dev["profiles"]:
        assert_quality(candidate["quality"])


def test_new_validation_rows_are_reproducible_disjoint_and_prepared_after_freeze():
    original = read(FIXTURES / "gsm8k-32.json")
    holdout = read(FIXTURES / "gsm8k-holdout-32-seed2731.json")
    frozen = read(PROFILE)
    assert holdout["sampleCount"] == len(holdout["samples"]) == 32
    assert holdout["profileSha256"] == sha(PROFILE)
    assert holdout["originalFixtureSha256"] == sha(FIXTURES / "gsm8k-32.json")
    assert holdout["profileFrozenAt"] == frozen["frozenAt"]
    assert moment(holdout["createdAt"]) >= moment(frozen["frozenAt"])
    original_rows = set(original["rowIndices"])
    assert original_rows.isdisjoint(holdout["rowIndices"])
    eligible = [index for index in range(original["fullSplitRowCount"]) if index not in original_rows]
    assert holdout["rowIndices"] == sorted(random.Random(2731).sample(eligible, 32))
    assert [row["rowIndex"] for row in holdout["samples"]] == holdout["rowIndices"]
    for key in ("repository", "revision", "sourceUrl", "sourceSha256", "fullSplitRowCount", "license"):
        assert holdout[key] == original[key]


@pytest.mark.parametrize("filename", FILES)
def test_each_evaluation_has_actual_outputs_and_the_unchanged_strict_grader(filename):
    report = read(DATA / filename)
    frozen = read(PROFILE)
    fixture_path = FIXTURES / ("gsm8k-32.json" if report["split"] == "regression" else "gsm8k-holdout-32-seed2731.json")
    fixture = read(fixture_path)
    assert report["status"] == "completed"
    assert report["phase"] == "evaluation"
    assert report["quality"]["sampleCount"] == 32
    assert report["profileSha256"] == sha(PROFILE)
    assert report["profileFrozenAt"] == frozen["frozenAt"]
    assert report["developmentEvidenceSha256"] == sha(DEVELOPMENT)
    assert report["fixtureSha256"] == sha(fixture_path)
    assert report["immutableEvidenceSha256"] == ORIGINAL_HASHES
    assert moment(report["capturedAt"]) >= moment(frozen["frozenAt"])
    assert moment(report["completedAt"]) >= moment(report["capturedAt"])
    assert report["model"]["revision"] == read(DATA / "model-qwen3-4b.json")["model"]["revision"]
    assert [{key: row[key] for key in ("rowIndex", "question", "expectedFinal")}
            for row in report["quality"]["samples"]] == fixture["samples"]
    assert report["dataset"] == {key: value for key, value in fixture.items() if key != "samples"}
    protocol = report["protocol"]
    assert protocol["maxTokens"] == 512 and protocol["seed"] == 1729
    assert protocol["thinkingEnabled"] is False
    assert "benchmark_public.numeric_final" in protocol["grading"]
    assert "no rescue parser" in protocol["grading"]
    assert "no fine-tuned weights" in protocol["intervention"]
    assert report["warmup"]["excluded"] is True
    assert report["protocol"]["productionApi"] is (report["condition"] == "improved")
    if report["condition"] == "improved":
        assert report["profile"] == frozen["profile"]
    else:
        assert report["profile"]["id"] == "archived-baseline"
        assert report["profile"]["userInstruction"] == ""
        assert report["profile"]["nativeHardSwitch"] is False
    assert_quality(report["quality"])
    assert report["memory"]["peakProcessRssBytes"] > 0
    assert report["memory"]["mlxPeakAllocatedBytes"] >= report["memory"]["mlxActiveAllocatedBytes"] > 0
    json.dumps(report, allow_nan=False)


def test_benchmark_runner_calls_the_existing_parser_without_rescue():
    spec = importlib.util.spec_from_file_location("benchmark_improvements", ROOT / "scripts/benchmark_improvements.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    for value, expected in (("694", None), ("# 694", None), ("#### NUMBER\n694", None),
                            ("#### 694 dollars", None), ("#### 694", "694"),
                            ("working\n#### 1,200.0", "1200"), ("#### -3.5", "-3.5")):
        assert module.base.numeric_final(value) == expected
    assert module.PROFILES["explicit-format-greedy"] == read(PROFILE)["profile"]


def test_public_improvement_snapshot_preserves_profiles_results_and_raw_outputs(reports):
    snapshot = benchmark_data.improvement_snapshot()
    assert snapshot is not None and snapshot["status"] == "completed"
    assert snapshot["profileSha256"] == sha(PROFILE)
    assert {profile["id"] for profile in snapshot["profiles"]} == {"original", "revised"}
    assert {dataset["id"] for dataset in snapshot["datasets"]} == {"regression", "validation"}
    for report, filename in zip(reports, FILES):
        public_id = "regression" if report["split"] == "regression" else "validation"
        profile_id = "original" if report["condition"] == "baseline" else "revised"
        dataset = next(item for item in snapshot["datasets"] if item["id"] == public_id)
        result = next(item for item in dataset["results"] if item["profileId"] == profile_id)
        for key, value in report["quality"].items():
            assert result[key] == value
        assert result["formatValidCount"] == sum(row["parsedFinal"] is not None and row["error"] is None for row in result["samples"])
        assert result["downloadUrl"] == "/static/data/benchmarks/" + filename
        assert result["memory"] == report["memory"]
    full = benchmark_data.benchmark_snapshot()
    assert full["improvement"] == snapshot
    for model in full["distributionModels"]:
        raw = next(read(DATA / name) for name in ("model-qwen3-4b.json", "model-qwen3-1-7b.json")
                   if read(DATA / name)["model"]["id"] == model["id"])
        assert model["trials"] == raw["latency"]["trials"]
        assert model["summary"] == raw["latency"]["summary"]


def test_answer_check_sets_use_latest_validation_and_keep_the_archive_distinct():
    snapshot = benchmark_data.benchmark_snapshot()
    comparisons = snapshot["answerChecks"]
    assert [comparison["id"] for comparison in comparisons] == ["validation", "regression", "archive"]
    for comparison in comparisons[:2]:
        dataset = next(item for item in snapshot["improvement"]["datasets"] if item["id"] == comparison["id"])
        assert comparison["sampleCount"] == dataset["sampleCount"] == 32
        assert len({row["id"] for row in comparison["rows"]}) == 2
        for row in comparison["rows"]:
            profile_id = "revised" if row["role"] == "current" else "original"
            result = next(item for item in dataset["results"] if item["profileId"] == profile_id)
            assert row["modelId"] == "Qwen/Qwen3-4B-MLX-4bit"
            assert row["downloadUrl"] == result["downloadUrl"]
            for key in ("correct", "sampleCount", "accuracyPercent", "ci95"):
                assert row["quality"][key] == result[key]
            assert row["formatMissCount"] == result["malformedFinalCount"]
            assert len(row["samples"]) == result["sampleCount"]
            assert [sample["correct"] for sample in row["samples"]] == [sample["correct"] for sample in result["samples"]]
    archive = comparisons[2]
    assert archive["displayDate"] == snapshot["archiveDate"]
    assert {row["modelId"] for row in archive["rows"]} == {model["id"] for model in snapshot["models"]}
    for row in archive["rows"]:
        model = next(item for item in snapshot["models"] if item["id"] == row["modelId"])
        for key, value in row["quality"].items():
            assert value == model["quality"][key]
        assert {"correct", "sampleCount", "accuracyPercent", "ci95"}.issubset(row["quality"])
        assert row["downloadUrl"] == model["downloadUrl"]
    latest = next(row for row in comparisons[0]["rows"] if row["role"] == "current")
    assert latest["quality"]["correct"] == 23
    assert latest["quality"]["accuracyPercent"] == 71.88
    assert next(row for row in archive["rows"] if row["role"] == "current")["quality"]["correct"] == 0


def test_answer_check_sets_fall_back_to_completed_archive_when_pair_is_unavailable(monkeypatch):
    monkeypatch.setattr(benchmark_data, "improvement_snapshot", lambda: None)
    snapshot = benchmark_data.benchmark_snapshot()
    assert [comparison["id"] for comparison in snapshot["answerChecks"]] == ["archive"]
    assert snapshot["improvement"] is None
    assert len(snapshot["answerChecks"][0]["rows"]) == len(snapshot["models"]) == 2
    for row in snapshot["answerChecks"][0]["rows"]:
        model = next(item for item in snapshot["models"] if item["id"] == row["modelId"])
        assert row["quality"]["accuracyPercent"] == model["quality"]["accuracyPercent"]


@pytest.mark.parametrize("change", ["missing", "running", "partial", "profile-hash", "paired-row", "overlap"])
def test_incomplete_or_unpaired_improvements_are_not_published(copied_reports, change):
    filename = "improvement-improved-holdout.json"
    path = copied_reports / filename
    if change == "missing":
        path.unlink()
    else:
        raw = read(path)
        if change == "running":
            raw["status"] = "running"
        elif change == "partial":
            raw["quality"]["samples"].pop()
        elif change == "profile-hash":
            raw["profileSha256"] = "0" * 64
        elif change == "paired-row":
            raw["quality"]["samples"][0]["rowIndex"] = 1318
        elif change == "overlap":
            original_index = read(DATA / "improvement-baseline-regression.json")["quality"]["samples"][0]["rowIndex"]
            raw["quality"]["samples"][0]["rowIndex"] = original_index
            paired_path = copied_reports / "improvement-baseline-holdout.json"
            paired = read(paired_path)
            paired["quality"]["samples"][0]["rowIndex"] = original_index
            paired_path.write_text(json.dumps(paired), encoding="utf-8")
        path.write_text(json.dumps(raw), encoding="utf-8")
    assert benchmark_data.improvement_snapshot() is None
