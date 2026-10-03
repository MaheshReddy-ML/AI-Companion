"""Check the published evidence and public page without executing inference."""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal, InvalidOperation
import hashlib
from html import unescape
import json
import math
from pathlib import Path
import random
import re
import statistics

from fastapi import Request
from fastapi.testclient import TestClient
import pytest

from app.services.local_mlx_chat import LocalMLXChatProvider


ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "app/static/data/benchmarks"
MODEL_FILES = ("model-qwen3-1-7b.json", "model-qwen3-4b.json")
FIXTURE = ROOT / "scripts/fixtures/gsm8k-32.json"


@pytest.fixture(autouse=True)
def prevent_inference(monkeypatch):
    def forbidden(*_args, **_kwargs):
        pytest.fail("Reading public benchmark evidence must never load or execute a model.")

    for name in ("_runtime_for", "generate", "stream"):
        monkeypatch.setattr(LocalMLXChatProvider, name, forbidden)


@pytest.fixture
def reports():
    return [json.loads((DATA / name).read_text(encoding="utf-8")) for name in MODEL_FILES]


@pytest.fixture
def client():
    from app.main import app

    # Avoid lifespan startup: these pages read files and need no DB or worker.
    return TestClient(app)


def assert_summary_matches_trials(summary, trials):
    values = sorted(row["latencyMs"] for row in trials if row["error"] is None)
    assert values, "A plotted summary needs successful measured observations."
    derived = {
        "medianMs": statistics.median(values),
        "p95Ms": values[math.ceil(.95 * len(values)) - 1],
        "minMs": values[0],
        "maxMs": values[-1],
        "stddevMs": statistics.pstdev(values),
    }
    for key, expected in derived.items():
        assert summary[key] == pytest.approx(round(expected, 3), abs=.001)


def numeric_final(output):
    if "####" not in output:
        return None
    literal = output.rpartition("####")[2].strip()
    if not re.fullmatch(r"[+-]?(?:[0-9]+(?:,[0-9]{3})*(?:\.[0-9]*)?|\.[0-9]+)", literal):
        return None
    try:
        value = Decimal(literal.replace(",", ""))
    except InvalidOperation:
        return None
    return value if value.is_finite() else None


def test_published_models_are_complete_finite_and_have_reproducible_protocol(reports):
    assert len({report["model"]["id"] for report in reports}) == 2
    assert {report["model"]["role"] for report in reports} == {"baseline", "current"}
    assert reports[0]["protocol"] == reports[1]["protocol"]
    assert reports[0]["environment"] == reports[1]["environment"]
    assert [
        (row["scenario"], row["repeat"], row["input"])
        for row in reports[0]["latency"]["trials"]
    ] == [
        (row["scenario"], row["repeat"], row["input"])
        for row in reports[1]["latency"]["trials"]
    ]
    for report in reports:
        assert report["schemaVersion"] == 1
        assert report["status"] == "completed"
        assert datetime.fromisoformat(report["completedAt"]) >= datetime.fromisoformat(report["capturedAt"])
        date.fromisoformat(report["displayDate"])
        assert re.fullmatch(r"[0-9a-f]{40}", report["model"]["revision"])
        assert report["model"]["quantization"] == "4-bit"
        json.dumps(report, allow_nan=False)
        protocol = report["protocol"]
        assert protocol["offline"] is True
        assert protocol["temperature"] == 0
        assert protocol["thinkingEnabled"] is False
        assert protocol["latencyRepeatsPerScenario"] == 4
        assert protocol["latencyMaxTokens"] > 0 and protocol["qualityMaxTokens"] > 0
        assert "not time to first token" in protocol["latencyDefinition"]
        assert "no history" in protocol["conversationContext"]
        assert "Nearest-rank" in protocol["p95Definition"]
        assert any("not the full benchmark" in note for note in protocol["limitations"])
        assert any("No human ratings" in note for note in protocol["limitations"])


@pytest.mark.parametrize("filename", MODEL_FILES)
def test_latency_statistics_are_derived_from_recorded_warm_trials(filename):
    report = json.loads((DATA / filename).read_text(encoding="utf-8"))
    latency = report["latency"]
    trials = latency["trials"]
    assert latency["sampleCount"] == len(trials) == 16
    assert latency["successfulSampleCount"] == sum(row["error"] is None for row in trials)
    assert report["warmup"]["excludedFromLatencySamples"] is True
    assert report["warmup"]["count"] == 1
    assert all(row["latencyMs"] > 0 and math.isfinite(row["latencyMs"]) for row in trials)
    assert_summary_matches_trials(latency["summary"], trials)
    scenario_ids = {row["scenario"] for row in trials}
    assert len(scenario_ids) == 4
    assert {scenario["id"] for scenario in latency["scenarios"]} == scenario_ids
    for scenario in latency["scenarios"]:
        selected = [row for row in trials if row["scenario"] == scenario["id"]]
        successful = [row for row in selected if row["error"] is None]
        assert len(selected) == report["protocol"]["latencyRepeatsPerScenario"]
        assert {row["repeat"] for row in selected} == {1, 2, 3, 4}
        assert scenario["sampleCount"] == len(successful)
        assert_summary_matches_trials(scenario, selected)
        assert scenario["outputTokensMedian"] == statistics.median(row["outputTokens"] for row in successful)


def test_models_use_identical_pinned_public_questions_and_fixture_hash(reports):
    fixture_bytes = FIXTURE.read_bytes()
    fixture = json.loads(fixture_bytes)
    assert fixture["repository"] == "https://github.com/openai/grade-school-math"
    assert fixture["split"] == "test"
    assert fixture["sampleCount"] == len(fixture["samples"]) == 32
    assert fixture["rowIndices"] == sorted(random.Random(fixture["seed"]).sample(range(fixture["fullSplitRowCount"]), 32))
    assert len(set(fixture["rowIndices"])) == 32
    assert fixture["sourceUrl"] == (
        "https://raw.githubusercontent.com/openai/grade-school-math/"
        + fixture["revision"] + "/grade_school_math/data/test.jsonl"
    )
    assert re.fullmatch(r"[0-9a-f]{40}", fixture["revision"])
    assert re.fullmatch(r"[0-9a-f]{64}", fixture["sourceSha256"])
    assert fixture["license"]["spdx"] == "MIT"
    assert "Copyright (c) 2021 OpenAI" in fixture["license"]["notice"]
    assert (FIXTURE.parent / "GSM8K-LICENSE.txt").read_text(encoding="utf-8") == fixture["license"]["notice"]
    metadata = {key: value for key, value in fixture.items() if key not in {"schemaVersion", "samples"}}
    for report in reports:
        quality = report["quality"]
        assert quality["fixtureSha256"] == hashlib.sha256(fixture_bytes).hexdigest()
        assert quality["dataset"] == metadata
        assert [row["rowIndex"] for row in quality["samples"]] == fixture["rowIndices"]
        assert [
            {key: row[key] for key in ("rowIndex", "question", "expectedFinal")}
            for row in quality["samples"]
        ] == fixture["samples"]


@pytest.mark.parametrize("filename", MODEL_FILES)
def test_quality_scores_and_sampling_interval_follow_recorded_answers(filename):
    report = json.loads((DATA / filename).read_text(encoding="utf-8"))
    quality = report["quality"]
    rows = quality["samples"]
    count = quality["sampleCount"]
    assert count == quality["completedSampleCount"] == len(rows) == 32
    correct = 0
    for row in rows:
        parsed = numeric_final(row["output"])
        if parsed is None:
            assert row["parsedFinal"] is None
        else:
            assert Decimal(row["parsedFinal"]) == parsed
        expected = row["error"] is None and parsed is not None and parsed == Decimal(row["expectedFinal"])
        assert row["correct"] is expected
        correct += int(expected)
    assert quality["correct"] == correct
    assert quality["accuracyPercent"] == round(correct / count * 100, 2)
    errors = sum(row["error"] is not None for row in rows)
    malformed = sum(row["error"] is None and numeric_final(row["output"]) is None for row in rows)
    mismatches = sum(row["error"] is None and numeric_final(row["output"]) is not None and not row["correct"] for row in rows)
    assert quality["generationErrorCount"] == errors
    assert quality["malformedFinalCount"] == malformed
    assert quality["numericMismatchCount"] == mismatches
    assert quality["possiblyTruncatedCount"] == sum(row["possiblyTruncated"] is True for row in rows)
    assert correct + errors + malformed + mismatches == count
    z = statistics.NormalDist().inv_cdf(.975)
    p = correct / count
    divisor = 1 + z * z / count
    centre = (p + z * z / (2 * count)) / divisor
    radius = z * math.sqrt(p * (1 - p) / count + z * z / (4 * count * count)) / divisor
    assert quality["ci95"]["low"] == pytest.approx(round(max(0, centre - radius) * 100, 2), abs=.01)
    assert quality["ci95"]["high"] == pytest.approx(round(min(1, centre + radius) * 100, 2), abs=.01)
    assert 0 <= quality["ci95"]["low"] <= quality["accuracyPercent"] <= quality["ci95"]["high"] <= 100
    assert "sampling uncertainty only" in quality["ci95Definition"]


def test_memory_is_labeled_as_process_peak_and_consistent_with_baseline(reports):
    for report in reports:
        memory = report["memory"]
        assert memory["peakProcessRssBytes"] >= memory["baselineProcessRssBytes"] > 0
        assert memory["peakProcessRssDeltaBytes"] == memory["peakProcessRssBytes"] - memory["baselineProcessRssBytes"]
        assert "whole-process high-water mark" in memory["definition"]
        assert "not model weights" in memory["definition"]


def test_public_snapshot_retains_measured_values_and_source_metadata(reports):
    from app.benchmark_data import benchmark_snapshot

    snapshot = benchmark_snapshot()
    assert snapshot["schemaVersion"] == 1
    date.fromisoformat(snapshot["snapshotDate"])
    json.dumps(snapshot, allow_nan=False)
    models = {model["id"]: model for model in snapshot["models"]}
    assert set(models) == {report["model"]["id"] for report in reports}
    for report in reports:
        model = models[report["model"]["id"]]
        assert model["label"] == report["model"]["label"]
        assert model["role"] == report["model"]["role"]
        assert model["protocol"] == report["protocol"]
        assert model["environment"] == report["environment"]
        assert model["sourceUrl"] == "https://huggingface.co/" + report["model"]["id"]
        assert model["latency"]["summary"] == report["latency"]["summary"]
        assert model["latency"]["scenarios"] == report["latency"]["scenarios"]
        for key in ("sampleCount", "correct", "accuracyPercent", "ci95"):
            assert model["quality"][key] == report["quality"][key]
        assert model["quality"]["dataset"] == report["quality"]["dataset"]
        assert model["memory"]["peakProcessRssBytes"] == report["memory"]["peakProcessRssBytes"]


def test_benchmarks_are_public_linked_and_separate_from_workspace_assets(client):
    response = client.get("/benchmarks")
    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    html = response.text
    assert "Benchmarks | Emora" in html
    assert "benchmark-page" in html
    assert "/static/js/benchmarks.js" in html
    assert "id=\"benchmark-data\"" in html
    for asset in ("workspace-editorial.css", "workspace-rail-unified.css", "workspace-collapse.css", "workspace-tools.js", "workspace-collapse.js", "state-cues.js", "/static/js/motion.js"):
        assert asset not in html
    assert "mobile-app-nav" not in html
    assert {"quality", "latency", "memory"} <= set(re.findall(r'data-benchmark-panel="([^"]+)"', html))
    home = client.get("/")
    assert home.status_code == 200
    assert re.search(r'<a\b[^>]*href="/benchmarks"', home.text)
    sitemap = client.get("/sitemap.xml")
    assert sitemap.status_code == 200
    assert "/benchmarks</loc>" in sitemap.text


def test_home_renders_with_original_context_before_benchmark_route_reload():
    from app.routers.pages import render_page

    request = Request({
        "type": "http", "method": "GET", "path": "/", "scheme": "http",
        "query_string": b"", "headers": [], "server": ("testserver", 80),
    })
    # An already-running process can load a new Jinja template while its old
    # Python route still supplies only the original page context.
    response = render_page(request, "home.html", "AI Companion")
    assert response.status_code == 200
    html = response.body.decode("utf-8")
    assert "No completed snapshot yet" in html
    assert "awaiting capture" in html
    assert re.search(r'<a\b[^>]*href="/benchmarks"', html)
    assert 'href="#technology"' in html
    assert not re.search(r'<div\b[^>]*class="[^"]*\blaunch-benchmark-row\b', html)


def test_downloaded_raw_evidence_matches_the_published_files(client, reports):
    for filename, report in zip(MODEL_FILES, reports):
        response = client.get("/static/data/benchmarks/" + filename)
        assert response.status_code == 200
        assert response.json() == report
        assert response.content == (DATA / filename).read_bytes()
        assert "application/json" in response.headers["content-type"]


def test_page_embeds_the_curated_snapshot_without_runtime_measurement(client):
    from app.benchmark_data import benchmark_snapshot

    html = client.get("/benchmarks").text
    embedded = re.search(r'<script\b(?=[^>]*\bid="benchmark-data")[^>]*>(.*?)</script>', html, re.S)
    assert embedded, "The page should include a local snapshot for its chart controls."
    # Jinja tojson preserves JSON entities; raw text needs no HTML entity parsing.
    assert json.loads(embedded.group(1)) == benchmark_snapshot()
    assert "https://github.com/openai/grade-school-math" in unescape(html)


def test_primary_answer_check_defaults_to_latest_validation_with_correct_raw_score(client):
    from app.benchmark_data import benchmark_snapshot

    snapshot = benchmark_snapshot()
    html = client.get("/benchmarks").text
    quality = html[html.index('id="panel-quality"'):html.index('id="panel-latency"')]
    selector = re.search(r'<select\b[^>]*data-quality-dataset[^>]*>(.*?)</select>', quality, re.S)
    assert selector, "The primary chart needs an explicit evidence-set selector."
    assert re.search(r'<option\b(?=[^>]*value="validation")(?=[^>]*\bselected)[^>]*>', selector.group(1))
    validation = quality[quality.index('data-quality-view="validation"'):quality.index('data-quality-view="regression"')]
    revised = next(row for row in snapshot["answerChecks"][0]["rows"] if row["role"] == "current")
    assert f'{revised["quality"]["accuracyPercent"]}%' in validation
    assert f'{revised["quality"]["correct"]}/{revised["quality"]["sampleCount"]}' in validation
    assert 'data-quality-view="archive"' in quality
    assert re.findall(r'data-quality-view="([^"]+)"', quality) == ["validation", "regression", "archive"]
