"""Read published measurements. Public requests never execute a benchmark."""
from __future__ import annotations

import json
import math
from pathlib import Path


DATA_DIR = Path(__file__).resolve().parent / "static" / "data" / "benchmarks"
MODEL_FILES = ("model-qwen3-4b.json", "model-qwen3-1-7b.json")
IMPROVEMENT_FILES = tuple(
    f"improvement-{condition}-{split}.json"
    for split in ("regression", "holdout")
    for condition in ("baseline", "improved")
)


def _complete_improvement(raw: dict) -> bool:
    """Reject partial or malformed artifacts before they reach a public template."""
    try:
        if raw["status"] != "completed":
            return False
        for key in ("profileSha256", "profileFrozenAt", "fixtureSha256", "capturedAt", "completedAt"):
            if not isinstance(raw[key], str) or not raw[key]:
                return False
        for key in ("profile", "environment", "protocol", "memory"):
            if not isinstance(raw[key], dict):
                return False
        if not isinstance(raw["memory"]["peakProcessRssBytes"], (int, float)):
            return False
        quality = raw["quality"]
        if quality["sampleCount"] != 32 or len(quality["samples"]) != 32:
            return False
        for key in ("correct", "accuracyPercent", "malformedFinalCount", "numericMismatchCount", "generationErrorCount"):
            if not isinstance(quality[key], (int, float)) or not math.isfinite(quality[key]):
                return False
        if not all(isinstance(quality["ci95"][key], (int, float)) and math.isfinite(quality["ci95"][key])
                   for key in ("low", "high")):
            return False
        for key in ("medianMs", "p95Ms"):
            value = quality["latencySummary"][key]
            if value is not None and (not isinstance(value, (int, float)) or not math.isfinite(value)):
                return False
        sample_keys = {"rowIndex", "question", "expectedFinal", "output", "parsedFinal", "correct",
                       "latencyMs", "outputTokens", "error"}
        if not all(isinstance(row, dict) and sample_keys.issubset(row)
                   for row in quality["samples"]):
            return False
        return len({row["rowIndex"] for row in quality["samples"]}) == 32
    except (KeyError, TypeError, ValueError):
        return False


def improvement_snapshot() -> dict | None:
    """Publish the paired experiment only after every recorded run completes."""
    reports = {}
    for filename in IMPROVEMENT_FILES:
        try:
            raw = json.loads((DATA_DIR / filename).read_text(encoding="utf-8"))
            if not _complete_improvement(raw):
                return None
            reports[(raw["split"], raw["condition"])] = (raw, filename)
        except (OSError, ValueError, KeyError, TypeError):
            return None
    expected = {(split, condition) for split in ("regression", "holdout")
                for condition in ("baseline", "improved")}
    if set(reports) != expected:
        return None
    frozen_hashes = {raw["profileSha256"] for raw, _ in reports.values()}
    if len(frozen_hashes) != 1:
        return None
    datasets = []
    for split, public_id, label in (("regression", "regression", "Original 32 questions"),
                                   ("holdout", "validation", "32 new validation questions")):
        results = []
        for condition, profile_id in (("baseline", "original"), ("improved", "revised")):
            raw, filename = reports[(split, condition)]
            quality = raw["quality"]
            results.append({
                **quality,
                "profileId": profile_id,
                "formatValidCount": sum(row["parsedFinal"] is not None and row["error"] is None
                                        for row in quality["samples"]),
                "downloadUrl": f"/static/data/benchmarks/{filename}",
                "memory": raw["memory"],
                "capturedAt": raw["capturedAt"],
            })
        if (reports[(split, "baseline")][0]["fixtureSha256"] != reports[(split, "improved")][0]["fixtureSha256"]
                or [{key: row[key] for key in ("rowIndex", "question", "expectedFinal")}
                    for row in results[0]["samples"]] !=
                   [{key: row[key] for key in ("rowIndex", "question", "expectedFinal")}
                    for row in results[1]["samples"]]):
            return None
        datasets.append({"id": public_id, "label": label, "sampleCount": 32,
                         "fixtureSha256": reports[(split, "improved")][0]["fixtureSha256"],
                         "results": results})
    original_rows = {row["rowIndex"] for row in datasets[0]["results"][0]["samples"]}
    validation_rows = {row["rowIndex"] for row in datasets[1]["results"][0]["samples"]}
    if original_rows & validation_rows:
        return None
    improved = reports[("regression", "improved")][0]
    original = reports[("regression", "baseline")][0]
    return {
        "status": "completed",
        "snapshotDate": max(raw["completedAt"][:10] for raw, _ in reports.values()),
        "capturedAt": max(raw["completedAt"] for raw, _ in reports.values()),
        "profileFrozenAt": improved["profileFrozenAt"],
        "profileSha256": improved["profileSha256"],
        "environment": improved["environment"],
        "protocol": improved["protocol"],
        "profiles": [
            {"id": "original", "label": "Original setup", "settings": original["profile"],
             "description": "Archived prompt rendering and the original answer instruction."},
            {"id": "revised", "label": "Revised setup", "settings": improved["profile"],
             "description": "Native thinking control and an explicit answer contract, selected on separate development questions."},
        ],
        "datasets": datasets,
        "developmentDownloadUrl": "/static/data/benchmarks/improvement-development.json",
    }


def benchmark_snapshot() -> dict:
    improvement = improvement_snapshot()
    latest_failure = None
    if improvement:
        validation = next(item for item in improvement["datasets"] if item["id"] == "validation")
        revised = next(item for item in validation["results"] if item["profileId"] == "revised")
        failures = [sample for sample in revised["samples"] if not sample["correct"]]
        latest_failure = next((sample for sample in failures if sample["parsedFinal"] is not None),
                              next(iter(failures), None))
    models = []
    distribution_models = []
    for filename in MODEL_FILES:
        try:
            raw = json.loads((DATA_DIR / filename).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if raw.get("status") != "completed":
            continue
        quality = raw["quality"]
        distribution_models.append({
            **raw["model"],
            "trials": raw["latency"]["trials"],
            "summary": raw["latency"]["summary"],
        })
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
    archive_date = max((m["displayDate"] for m in models), default=None)
    answer_checks = []
    if improvement:
        for dataset_id in ("validation", "regression"):
            dataset = next(item for item in improvement["datasets"] if item["id"] == dataset_id)
            rows = []
            for profile_id in ("revised", "original"):
                result = next(item for item in dataset["results"] if item["profileId"] == profile_id)
                rows.append({
                    "id": f"4b-{profile_id}", "modelId": "Qwen/Qwen3-4B-MLX-4bit",
                    "label": "Qwen3 4B", "setupLabel": f"{profile_id.capitalize()} setup",
                    "role": "current" if profile_id == "revised" else "baseline",
                    "quality": {key: result[key] for key in ("sampleCount", "correct", "accuracyPercent", "ci95",
                                "malformedFinalCount", "numericMismatchCount", "generationErrorCount")},
                    "formatMissCount": result["malformedFinalCount"],
                    "downloadUrl": result["downloadUrl"],
                    "samples": [{"rowIndex": sample["rowIndex"], "correct": sample["correct"],
                                 "formatMiss": sample["parsedFinal"] is None}
                                for sample in result["samples"]],
                })
            answer_checks.append({
                "id": dataset_id, "label": "New validation questions" if dataset_id == "validation" else "Original questions",
                "displayDate": improvement["snapshotDate"], "sampleCount": dataset["sampleCount"], "rows": rows,
                "description": "32 disjoint questions created after profile freeze; seed 2731." if dataset_id == "validation"
                               else "The original 32 previously inspected questions, rerun with both setups; seed 1729.",
            })
    if models:
        answer_checks.append({
            "id": "archive", "label": "Archived model comparison", "displayDate": archive_date,
            "sampleCount": models[0]["quality"]["sampleCount"],
            "description": "Original Qwen3 4B and 1.7B runs with the same original questions and archived instructions.",
            "rows": [{**{key: model[key] for key in ("id", "label", "role", "samples", "downloadUrl", "formatMissCount")},
                      "modelId": model["id"],
                      "quality": {key: model["quality"][key] for key in ("sampleCount", "correct", "accuracyPercent", "ci95",
                                  "malformedFinalCount", "numericMismatchCount", "generationErrorCount")},
                      "setupLabel": "Archived 4B setup" if model["role"] == "current" else "Earlier 1.7B baseline"}
                     for model in models],
        })
    return {
        "schemaVersion": 1,
        "snapshotDate": improvement["snapshotDate"] if improvement else max((m["displayDate"] for m in models), default=None),
        "models": models,
        "archiveDate": archive_date,
        "answerChecks": answer_checks,
        "latestFailureExample": latest_failure,
        "distributionModels": distribution_models,
        "distributionAxisMax": math.ceil(max((trial["latencyMs"] for model in distribution_models
                                               for trial in model["trials"]), default=1) / 200) * 200,
        "latencyAxisMax": math.ceil(max(medians, default=1) / 100) * 100,
        "memoryAxisMax": math.ceil(max((m["peakGiB"] for m in models), default=1)),
        "environment": models[0]["environment"] if models else {},
        "improvement": improvement,
    }
