"""Publish a small reproducible local pilot, using only public/synthetic inputs.

Prepare the MIT-licensed public fixture once (network access):
    ../.venv/bin/python scripts/benchmark_public.py --prepare-fixture

Then run each cached model in a separate process, sequentially (offline):
    HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 ../.venv/bin/python \
        scripts/benchmark_public.py --model Qwen/Qwen3-4B-MLX-4bit \
        --output app/static/data/benchmarks/model-qwen3-4b.json

This measures application-provider response latency and a 32-question numeric
exact-match pilot. It is not a full GSM8K evaluation or a quality comparison
with externally published models. No account data, database, tools, or fallback
provider are used. Fixture preparation is the only network-capable operation.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import hashlib
import importlib.metadata
import json
import math
import os
from pathlib import Path
import platform
import random
import re
import resource
import statistics
import subprocess
import sys
import time
from zoneinfo import ZoneInfo


ROOT = Path(__file__).resolve().parent.parent
FIXTURE = ROOT / "scripts/fixtures/gsm8k-32.json"
SEED = 1729
QUALITY_SAMPLE_COUNT = 32
LATENCY_REPEATS = 4
LATENCY_MAX_TOKENS = 96
QUALITY_MAX_TOKENS = 512
MODELS = {
    "Qwen/Qwen3-1.7B-MLX-4bit": ("Qwen3 1.7B", "baseline"),
    "Qwen/Qwen3-4B-MLX-4bit": ("Qwen3 4B", "current"),
}
SCENARIOS = [
    ("greeting", "A simple hello", "Hello. How are you today?"),
    ("celebration", "A small celebration", "I finished a difficult coding exercise today."),
    ("explanation", "A clear explanation", "Explain backpropagation simply in two sentences."),
    ("goodnight", "A quiet goodnight", "Good night, see you tomorrow."),
]
LATENCY_SYSTEM = "Reply naturally and concisely in at most two sentences."
QUALITY_SYSTEM = (
    "Solve the grade-school arithmetic problem. Show brief calculations, then "
    "put the final numeric answer on a separate last line in the exact form "
    "#### NUMBER. Do not add text after that line."
)
NUMBER_PATTERN = re.compile(r"[-+]?(?:\d+(?:,\d{3})*(?:\.\d*)?|\.\d+)")


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def write_json(path: Path, report: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    temporary.replace(path)


def numeric_final(text: str) -> str | None:
    """Accept only a final #### marker followed by a signed numeric literal."""
    if "####" not in text:
        return None
    candidate = text.rsplit("####", 1)[1].strip()
    if not NUMBER_PATTERN.fullmatch(candidate):
        return None
    try:
        value = Decimal(candidate.replace(",", ""))
    except InvalidOperation:
        return None
    if not value.is_finite():
        return None
    return format(value.normalize(), "f")


def prepare_fixture() -> int:
    """Freeze uniform sample indices against an immutable official Git commit."""
    if FIXTURE.exists():
        raise RuntimeError("Fixture already exists; retain the published sample instead of replacing it.")
    from urllib.request import Request, urlopen

    def fetch(url: str) -> bytes:
        request = Request(url, headers={"User-Agent": "Emora-public-benchmark/1", "Accept": "application/vnd.github+json"})
        with urlopen(request, timeout=45) as response:
            return response.read()

    commit_api = "https://api.github.com/repos/openai/grade-school-math/commits/master"
    revision = json.loads(fetch(commit_api))["sha"]
    if not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise RuntimeError("Unexpected dataset revision.")
    source_url = f"https://raw.githubusercontent.com/openai/grade-school-math/{revision}/grade_school_math/data/test.jsonl"
    license_url = f"https://raw.githubusercontent.com/openai/grade-school-math/{revision}/LICENSE"
    source = fetch(source_url)
    license_text = fetch(license_url).decode("utf-8")
    if "MIT License" not in license_text or "Copyright (c) 2021 OpenAI" not in license_text:
        raise RuntimeError("The expected dataset license was not found.")
    rows = [json.loads(line) for line in source.decode("utf-8").splitlines() if line.strip()]
    indices = sorted(random.Random(SEED).sample(range(len(rows)), QUALITY_SAMPLE_COUNT))
    samples = []
    for index in indices:
        expected = numeric_final(rows[index]["answer"])
        if expected is None:
            raise RuntimeError(f"Public reference row {index} does not have a numeric final answer.")
        samples.append({"rowIndex": index, "question": rows[index]["question"], "expectedFinal": expected})
    fixture = {
        "schemaVersion": 1,
        "name": "GSM8K test: fixed 32-question local pilot",
        "createdAt": utc_now(),
        "repository": "https://github.com/openai/grade-school-math",
        "revision": revision,
        "sourceUrl": source_url,
        "sourceSha256": sha256(source),
        "split": "test",
        "fullSplitRowCount": len(rows),
        "sampleCount": len(samples),
        "seed": SEED,
        "sampling": "Uniform without replacement using Python random.Random(1729).sample; sorted original zero-based row indices.",
        "rowIndices": indices,
        "license": {"spdx": "MIT", "sourceUrl": license_url, "notice": license_text},
        "samples": samples,
    }
    write_json(FIXTURE, fixture)
    (FIXTURE.parent / "GSM8K-LICENSE.txt").write_text(license_text, encoding="utf-8")
    print(json.dumps({"fixture": "scripts/fixtures/gsm8k-32.json", "revision": revision, "fullRows": len(rows), "sampleCount": len(samples)}), flush=True)
    return 0


def percentile95(values: list[float]) -> float | None:
    if not values:
        return None
    return sorted(values)[math.ceil(0.95 * len(values)) - 1]


def latency_summary(values: list[float]) -> dict:
    if not values:
        return {"medianMs": None, "p95Ms": None, "minMs": None, "maxMs": None, "stddevMs": None}
    return {
        "medianMs": round(statistics.median(values), 3),
        "p95Ms": round(percentile95(values), 3),
        "minMs": round(min(values), 3),
        "maxMs": round(max(values), 3),
        "stddevMs": round(statistics.pstdev(values), 3),
    }


def wilson95(correct: int, count: int) -> dict:
    z = 1.959963984540054
    proportion = correct / count
    denominator = 1 + z * z / count
    centre = (proportion + z * z / (2 * count)) / denominator
    half = z * math.sqrt(proportion * (1 - proportion) / count + z * z / (4 * count * count)) / denominator
    return {"low": round(max(0, centre - half) * 100, 2), "high": round(min(1, centre + half) * 100, 2)}


def add_quality_diagnostics(quality: dict) -> None:
    """Expose strict-format failures separately without changing any scores."""
    samples = quality["samples"]
    quality["malformedFinalCount"] = sum(row["error"] is None and row["parsedFinal"] is None for row in samples)
    quality["numericMismatchCount"] = sum(row["error"] is None and row["parsedFinal"] is not None and not row["correct"] for row in samples)
    quality["generationErrorCount"] = sum(row["error"] is not None for row in samples)
    quality["possiblyTruncatedCount"] = sum(row["possiblyTruncated"] is True for row in samples)
    quality["diagnosticsDefinition"] = "Correct, malformedFinalCount, numericMismatchCount, and generationErrorCount partition the sample; possiblyTruncatedCount may overlap. Missing markers are format failures even when an ungraded final number happens to be mathematically right."


def rss_bytes() -> int:
    value = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return value if sys.platform == "darwin" else value * 1024


def cached_snapshot(model_id: str) -> tuple[Path, str]:
    # Do not publish this path. Only the immutable revision is public metadata.
    hub_root = Path(os.environ.get("HF_HUB_CACHE", str(Path.home() / ".cache/huggingface/hub")))
    model_root = hub_root / ("models--" + model_id.replace("/", "--"))
    revision = (model_root / "refs/main").read_text(encoding="utf-8").strip()
    snapshot = model_root / "snapshots" / revision
    if not re.fullmatch(r"[0-9a-f]{40}", revision) or not snapshot.is_dir():
        raise RuntimeError("Requested model revision is not already cached.")
    if not (snapshot / "config.json").exists() or not any(snapshot.glob("*.safetensors")):
        raise RuntimeError("Cached model snapshot is incomplete.")
    return snapshot, revision


def environment_metadata() -> dict:
    versions = {}
    for name in ["mlx", "mlx-lm", "transformers", "huggingface-hub"]:
        versions[name] = importlib.metadata.version(name)
    cpu = subprocess.check_output(["sysctl", "-n", "machdep.cpu.brand_string"], text=True).strip()
    memory = int(subprocess.check_output(["sysctl", "-n", "hw.memsize"], text=True).strip())
    return {
        "chip": cpu,
        "physicalMemoryBytes": memory,
        "os": platform.system(),
        "osVersion": platform.mac_ver()[0],
        "architecture": platform.machine(),
        "pythonVersion": platform.python_version(),
        "packages": versions,
        "execution": "Native Apple Silicon MLX / Metal; standalone process per model; models run sequentially.",
        "concurrentWorkload": "No workload isolation; operating system and local application/browser activity may affect timings.",
    }


def benchmark(model_id: str, output: Path) -> int:
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
    sys.path.insert(0, str(ROOT))
    import mlx.core as mx
    from app.services.local_mlx_chat import LocalMLXChatProvider

    fixture_bytes = FIXTURE.read_bytes()
    fixture = json.loads(fixture_bytes)
    if fixture["sampleCount"] != QUALITY_SAMPLE_COUNT or len(fixture["samples"]) != QUALITY_SAMPLE_COUNT:
        raise RuntimeError("The published fixture must contain exactly 32 questions.")
    snapshot, revision = cached_snapshot(model_id)
    label, role = MODELS[model_id]
    captured_at = utc_now()
    baseline_rss = rss_bytes()
    provider = LocalMLXChatProvider()
    mx.random.seed(SEED)
    random.seed(SEED)
    report = {
        "schemaVersion": 1,
        "status": "running",
        "capturedAt": captured_at,
        "displayDate": datetime.now(ZoneInfo("Asia/Kolkata")).date().isoformat(),
        "model": {"id": model_id, "label": label, "role": role, "revision": revision, "quantization": "4-bit"},
        "environment": environment_metadata(),
        "protocol": {
            "provider": "app.services.local_mlx_chat.LocalMLXChatProvider",
            "offline": True,
            "temperature": 0,
            "seed": SEED,
            "thinkingEnabled": False,
            "latencyMaxTokens": LATENCY_MAX_TOKENS,
            "qualityMaxTokens": QUALITY_MAX_TOKENS,
            "latencyRepeatsPerScenario": LATENCY_REPEATS,
            "latencySystemPrompt": LATENCY_SYSTEM,
            "qualitySystemPrompt": QUALITY_SYSTEM,
            "conversationContext": "One system message and one public or synthetic user message per request; no history, account context, examples, retrieval, tools, or remote fallback.",
            "latencyDefinition": "Wall-clock total synchronous provider response in milliseconds, including formatting, decoding, and cleanup; not time to first token or audio.",
            "tokenCountDefinition": "Visible cleaned response re-tokenized with the cached model tokenizer, add_special_tokens=False; not the original generator token count.",
            "truncationDefinition": "possiblyTruncated is true when re-tokenized visible output reaches the cap; the provider does not expose actual stop reason, so false does not guarantee a complete answer.",
            "p95Definition": "Nearest-rank: sorted observations[ceil(0.95 * n) - 1].",
            "stddevDefinition": "Population standard deviation over the recorded observations.",
            "limitations": [
                "Small local pilot: 16 warm latency observations and 32 of 1319 GSM8K test questions, not the full benchmark.",
                "Outputs vary in length; total response latency is not standardized throughput.",
                "Greedy decoding and a fixed seed improve repeatability but do not eliminate runtime or hardware variation.",
                "GSM8K may occur in pretrained-model training data; this is not a decontaminated generalization test.",
                "No human ratings, emotional accuracy, safety score, production load test, or comparison with vendor-published evaluations.",
            ],
        },
        "latency": {"sampleCount": 0, "trials": [], "summary": latency_summary([]), "scenarios": []},
        "quality": {
            "name": "GSM8K local pilot",
            "sampleCount": QUALITY_SAMPLE_COUNT,
            "completedSampleCount": 0,
            "correct": 0,
            "accuracyPercent": None,
            "ci95": None,
            "metric": "Numeric exact match after a final #### marker, normalized with Python Decimal; missing/malformed answers and generation errors count as incorrect.",
            "ci95Definition": "Wilson score interval, z=1.959963984540054, percentages; sampling uncertainty only, not model reliability.",
            "dataset": {key: value for key, value in fixture.items() if key not in {"samples", "schemaVersion"}},
            "fixtureSha256": sha256(fixture_bytes),
            "samples": [],
        },
        "memory": {"peakProcessRssBytes": rss_bytes(), "baselineProcessRssBytes": baseline_rss, "definition": "OS ru_maxrss whole-process high-water mark, including model, tokenizer, runtime, buffers, and Python; not model weights or total system memory."},
    }

    def checkpoint() -> None:
        report["memory"]["peakProcessRssBytes"] = rss_bytes()
        report["memory"]["peakProcessRssDeltaBytes"] = max(0, rss_bytes() - baseline_rss)
        write_json(output, report)

    checkpoint()
    print(f"{label}: loading pinned cached revision and warming once", flush=True)
    warmup_started = time.perf_counter()
    # Preserve the archived prompt policy when replaying this original protocol.
    provider.generate(model_id=str(snapshot), messages=[{"role": "system", "content": LATENCY_SYSTEM}, {"role": "user", "content": "Hello. Please reply with a short greeting."}], max_tokens=LATENCY_MAX_TOKENS, temperature=0, enable_thinking=False, legacy_thinking_directive=True)
    warmup_ms = (time.perf_counter() - warmup_started) * 1000
    report["warmup"] = {"excludedFromLatencySamples": True, "count": 1, "totalResponseMs": round(warmup_ms, 3), "modelLoadMs": provider.runtime_stats()["lastModelLoadMs"], "modelLoadDefinition": "Provider load() wall-clock duration from already-cached pinned weights; includes model initialization and weight loading, excludes initial Python runtime imports and download."}
    tokenizer = provider._runtime[1]

    def generate_row(system_prompt: str, question: str, cap: int) -> dict:
        started = time.perf_counter()
        try:
            response = provider.generate(model_id=str(snapshot), messages=[{"role": "system", "content": system_prompt}, {"role": "user", "content": question}], max_tokens=cap, temperature=0, enable_thinking=False, legacy_thinking_directive=True)
            elapsed = (time.perf_counter() - started) * 1000
            tokens = len(tokenizer.encode(response, add_special_tokens=False))
            return {"output": response, "latencyMs": round(elapsed, 3), "outputTokens": tokens, "outputWords": len(response.split()), "visibleWordsPerSecond": round(len(response.split()) / max(elapsed / 1000, 0.001), 3), "possiblyTruncated": tokens >= cap, "error": None}
        except Exception as exc:
            return {"output": "", "latencyMs": round((time.perf_counter() - started) * 1000, 3), "outputTokens": 0, "outputWords": 0, "visibleWordsPerSecond": 0, "possiblyTruncated": None, "error": {"type": type(exc).__name__, "message": "Local generation failed; no fallback was attempted."}}

    for repeat in range(1, LATENCY_REPEATS + 1):
        for scenario_id, scenario_label, question in SCENARIOS:
            row = {"scenario": scenario_id, "label": scenario_label, "repeat": repeat, "input": question, **generate_row(LATENCY_SYSTEM, question, LATENCY_MAX_TOKENS)}
            report["latency"]["trials"].append(row)
            print(f"{label}: latency {len(report['latency']['trials'])}/16, {scenario_id}, {row['latencyMs']:.1f} ms", flush=True)
            checkpoint()
    successful = [row for row in report["latency"]["trials"] if row["error"] is None]
    report["latency"]["sampleCount"] = len(report["latency"]["trials"])
    report["latency"]["successfulSampleCount"] = len(successful)
    report["latency"]["summary"] = latency_summary([row["latencyMs"] for row in successful])
    for scenario_id, label_text, _ in SCENARIOS:
        selected = [row for row in successful if row["scenario"] == scenario_id]
        report["latency"]["scenarios"].append({"id": scenario_id, "label": label_text, "sampleCount": len(selected), **latency_summary([row["latencyMs"] for row in selected]), "outputTokensMedian": statistics.median([row["outputTokens"] for row in selected]) if selected else None})
    checkpoint()

    for number, fixture_row in enumerate(fixture["samples"], 1):
        measured = generate_row(QUALITY_SYSTEM, fixture_row["question"], QUALITY_MAX_TOKENS)
        parsed = numeric_final(measured["output"])
        correct = parsed is not None and Decimal(parsed) == Decimal(fixture_row["expectedFinal"])
        report["quality"]["samples"].append({**fixture_row, **measured, "parsedFinal": parsed, "correct": correct})
        report["quality"]["completedSampleCount"] = number
        report["quality"]["correct"] += int(correct)
        print(f"{report['model']['label']}: GSM8K {number}/32, {'correct' if correct else 'incorrect'}, {measured['latencyMs']:.1f} ms", flush=True)
        checkpoint()
    quality = report["quality"]
    quality["accuracyPercent"] = round(quality["correct"] / QUALITY_SAMPLE_COUNT * 100, 2)
    quality["ci95"] = wilson95(quality["correct"], QUALITY_SAMPLE_COUNT)
    add_quality_diagnostics(quality)
    report["status"] = "completed"
    report["completedAt"] = utc_now()
    checkpoint()
    print(json.dumps({"model": model_id, "status": report["status"], "latency": report["latency"]["summary"], "qualityCorrect": quality["correct"], "qualityAccuracyPercent": quality["accuracyPercent"], "peakProcessRssBytes": report["memory"]["peakProcessRssBytes"]}), flush=True)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--prepare-fixture", action="store_true", help="Download and freeze the official public dataset and its license once.")
    parser.add_argument("--model", choices=sorted(MODELS), help="Already-cached local model; run each model in a separate process.")
    parser.add_argument("--output", type=Path, help="Public JSON artifact path.")
    args = parser.parse_args()
    if args.prepare_fixture:
        if args.model or args.output:
            parser.error("Fixture preparation and offline model execution are separate operations.")
        return prepare_fixture()
    if not args.model or not args.output:
        parser.error("Supply --model and --output, or --prepare-fixture.")
    return benchmark(args.model, args.output)


if __name__ == "__main__":
    raise SystemExit(main())
