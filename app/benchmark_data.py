"""Read published measurements. Public requests never execute a benchmark."""
from __future__ import annotations

import json
import math
from pathlib import Path


DATA_DIR = Path(__file__).resolve().parent / "static" / "data" / "benchmarks"
MODEL_FILES = ("model-qwen3-4b.json", "model-qwen3-1-7b.json")


def benchmark_snapshot() -> dict:
    models = []
    for filename in MODEL_FILES:
        try:
            raw = json.loads((DATA_DIR / filename).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if raw.get("status") != "completed":
            continue
        quality = raw["quality"]
        models.append({
            **raw["model"],
            "capturedAt": raw["capturedAt"],
            "displayDate": raw["displayDate"],
            "downloadUrl": f"/static/data/benchmarks/{filename}",
            "sourceUrl": f"https://huggingface.co/{raw['model']['id']}",
            "environment": raw["environment"],
            "protocol": raw["protocol"],
            "latency": {key: value for key, value in raw["latency"].items() if key != "trials"},
            "quality": {key: value for key, value in quality.items() if key != "samples"},
            "memory": raw["memory"],
            "peakGiB": raw["memory"]["peakProcessRssBytes"] / 1024 ** 3,
            "samples": [{"rowIndex": sample["rowIndex"], "correct": sample["correct"],
                         "formatMiss": sample["parsedFinal"] is None}
                        for sample in quality["samples"]],
            "failureExample": next((sample for sample in quality["samples"] if not sample["correct"]), None),
            "formatMissCount": sum(sample["parsedFinal"] is None for sample in quality["samples"]),
        })
    medians = [value for model in models for value in
               [model["latency"]["summary"]["medianMs"], *[s["medianMs"] for s in model["latency"]["scenarios"]]]]
    return {
        "schemaVersion": 1,
        "snapshotDate": max((m["displayDate"] for m in models), default=None),
        "models": models,
        "latencyAxisMax": math.ceil(max(medians, default=1) / 100) * 100,
        "memoryAxisMax": math.ceil(max((m["peakGiB"] for m in models), default=1)),
        "environment": models[0]["environment"] if models else {},
    }
