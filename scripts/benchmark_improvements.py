"""Reproducible inference/prompt experiments; no model weights are trained.

Development uses eight independent hand-authored arithmetic probes. A profile
must be frozen before preparing a disjoint GSM8K holdout or evaluating it.
All grading reuses benchmark_public.numeric_final without a fallback parser.
All native runs are offline and use the pinned, already-cached Qwen3 4B model.
The original two model snapshots and original GSM8K fixture are never written.
"""
from __future__ import annotations

import argparse
from decimal import Decimal
import hashlib
import inspect
import json
import os
from pathlib import Path
import random
import sys
import time

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import benchmark_public as base

MODEL = "Qwen/Qwen3-4B-MLX-4bit"
DEV_FIXTURE = ROOT / "scripts/fixtures/improvement-development-8.json"
PROFILE_FIXTURE = ROOT / "scripts/fixtures/improvement-profile.json"
HOLDOUT_FIXTURE = ROOT / "scripts/fixtures/gsm8k-holdout-32-seed2731.json"
DEV_OUTPUT = ROOT / "app/static/data/benchmarks/improvement-development.json"
EVAL_OUTPUT = ROOT / "app/static/data/benchmarks/improvement-evaluation.json"
SEED = 1729
MAX_TOKENS = 512
FORMAT_INSTRUCTION = (
    "Show brief calculations. On the final line, write the four literal "
    "characters ####, one space, and only the numeric answer. "
    "Do not write a currency symbol, units, a code fence, bold formatting, "
    "or any words after the number."
)
PROFILES = {
    "archived-baseline": {
        "id": "archived-baseline", "label": "Original application inference",
        "systemPrompt": base.QUALITY_SYSTEM, "userInstruction": "",
        "nativeHardSwitch": False, "temperature": 0, "topP": 0, "topK": 0, "minP": 0,
    },
    "explicit-format-greedy": {
        "id": "explicit-format-greedy", "label": "Explicit user output contract / greedy",
        "systemPrompt": base.QUALITY_SYSTEM, "userInstruction": FORMAT_INSTRUCTION,
        "nativeHardSwitch": True, "temperature": 0, "topP": 0, "topK": 0, "minP": 0,
    },
    "explicit-format-qwen": {
        "id": "explicit-format-qwen", "label": "Explicit user output contract / Qwen sampling",
        "systemPrompt": base.QUALITY_SYSTEM, "userInstruction": FORMAT_INSTRUCTION,
        "nativeHardSwitch": True, "temperature": 0.7, "topP": 0.8, "topK": 20, "minP": 0,
        "samplingSource": "https://huggingface.co/Qwen/Qwen3-4B#best-practices",
    },
    "literal-final-greedy": {
        "id": "literal-final-greedy", "label": "Literal answer line / greedy",
        "systemPrompt": "Solve the grade-school arithmetic problem accurately. Follow the exact output format requested by the user.",
        "userInstruction": "Return exactly one plain-text line. Start that line with four literal hash characters and one space, then write only the final numeric answer. Do not show calculations, headings, placeholder words, units, currency symbols, code fences, or explanations.",
        "nativeHardSwitch": True, "temperature": 0, "topP": 0, "topK": 0, "minP": 0,
    },
}
DEVELOPMENT_SAMPLES = [
    ("addition", "A shelf has 18 books. Someone adds 27 books. How many books are on the shelf now?", "45"),
    ("purchase", "Three notebooks cost 8 dollars each. A coupon takes 5 dollars off the total. What is the final cost in dollars?", "19"),
    ("fraction", "A basket has 28 apples. Three quarters of them are green. How many green apples are there?", "21"),
    ("percentage", "A class has 80 students. Fifteen percent cycle to school. How many students cycle?", "12"),
    ("rate", "A train travels at 72 kilometers per hour for one and a half hours. How many kilometers does it travel?", "108"),
    ("signed-number", "The temperature starts at minus 3 degrees. It rises 11 degrees and then falls 6 degrees. What is the final temperature?", "2"),
    ("ratio", "Red and blue marbles are in the ratio 2 to 3. There are 30 marbles total. How many marbles are red?", "12"),
    ("multi-step", "Four boxes each contain 6 pens. Seven pens are given away, then 5 more pens are bought. How many pens are there now?", "22"),
]


def file_sha(path: Path) -> str:
    return base.sha256(path.read_bytes())


def immutable_evidence() -> dict:
    return {
        name: file_sha(ROOT / name)
        for name in ["scripts/fixtures/gsm8k-32.json", "app/static/data/benchmarks/model-qwen3-4b.json", "app/static/data/benchmarks/model-qwen3-1-7b.json"]
    }


def prepare_development() -> dict:
    if DEV_FIXTURE.exists():
        return json.loads(DEV_FIXTURE.read_text())
    result = {
        "schemaVersion": 1, "name": "Independent arithmetic development probes",
        "createdAt": base.utc_now(), "sampleCount": 8,
        "source": "Eight hand-authored public arithmetic probes, independent of all GSM8K rows.",
        "purpose": "Profile selection only; not a representative quality benchmark or an evaluation holdout.",
        "samples": [{"id": sid, "question": question, "expectedFinal": answer} for sid, question, answer in DEVELOPMENT_SAMPLES],
    }
    base.write_json(DEV_FIXTURE, result)
    return result


def initialize_runtime(profile: dict, provider=None, production: bool = False):
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
    sys.path.insert(0, str(ROOT))
    import mlx.core as mx
    from app.services.local_mlx_chat import LocalMLXChatProvider

    mx.random.seed(SEED)
    random.seed(SEED)
    snapshot, revision = base.cached_snapshot(MODEL)
    if provider is None:
        provider = LocalMLXChatProvider()
        provider._runtime_for(str(snapshot))
    model, tokenizer, generator, factory = provider._runtime
    if production:
        parameters = inspect.signature(provider.generate).parameters
        required = {"top_p", "top_k", "min_p", "response_format_instruction"}
        if not required.issubset(parameters):
            raise RuntimeError("Production provider needs explicit sampler/output-contract arguments before final evaluation.")
    else:
        # Experiments alter the real sampler/prompt before generation, never the output.
        from mlx_lm.sample_utils import make_sampler
        provider._runtime = (model, tokenizer, generator, lambda **kwargs: make_sampler(temp=profile["temperature"], top_p=profile["topP"], top_k=profile["topK"], min_p=profile["minP"]))
        if profile["nativeHardSwitch"]:
            def native_prompt(tokenizer, messages, enable_thinking, tools=None, **ignored):
                template_kwargs = {"add_generation_prompt": True, "enable_thinking": enable_thinking}
                if tools:
                    template_kwargs["tools"] = tools
                return tokenizer.apply_chat_template([dict(message) for message in messages], **template_kwargs)
            provider._render_prompt = native_prompt
        else:
            def archived_prompt(tokenizer, messages, enable_thinking, tools=None, **ignored):
                # Frozen prechange rendering policy, independent of modern
                # production defaults or optional output-contract plumbing.
                copied = [dict(item) for item in messages]
                if copied and copied[-1].get("role") == "user":
                    directive = "/think" if enable_thinking else "/no_think"
                    copied[-1]["content"] = f"{copied[-1].get('content', '').rstrip()}\n{directive}"
                kwargs = {"add_generation_prompt": True, "enable_thinking": enable_thinking}
                if tools:
                    kwargs["tools"] = tools
                try:
                    return tokenizer.apply_chat_template(copied, **kwargs)
                except TypeError:
                    kwargs.pop("enable_thinking")
                    return tokenizer.apply_chat_template(copied, **kwargs)
            provider._render_prompt = archived_prompt
    return provider, tokenizer, snapshot, revision, mx


def run_sample(provider, tokenizer, snapshot: Path, profile: dict, sample: dict, production: bool = False) -> dict:
    question = sample["question"]
    user_content = question
    if profile["userInstruction"] and not production:
        user_content += "\n\n" + profile["userInstruction"]
    messages = [{"role": "system", "content": profile["systemPrompt"]}, {"role": "user", "content": user_content}]
    kwargs = dict(model_id=str(snapshot), messages=messages, max_tokens=MAX_TOKENS, temperature=profile["temperature"], enable_thinking=False)
    if production:
        kwargs.update(top_p=profile["topP"], top_k=profile["topK"], min_p=profile["minP"], response_format_instruction=profile["userInstruction"] or None)
    # Public prompt provenance, before generation. The production method owns
    # suffix placement; record its caller inputs plus the exact public contract.
    rendered_messages = [dict(message) for message in messages]
    if production and profile["userInstruction"]:
        rendered_messages[-1]["content"] += "\n\n" + profile["userInstruction"]
    rendered = provider._render_prompt(tokenizer, rendered_messages, False)
    prompt_bytes = json.dumps(rendered, ensure_ascii=False).encode()
    started = time.perf_counter()
    try:
        output = provider.generate(**kwargs)
        elapsed = (time.perf_counter() - started) * 1000
        tokens = len(tokenizer.encode(output, add_special_tokens=False))
        parsed = base.numeric_final(output)
        correct = parsed is not None and Decimal(parsed) == Decimal(sample["expectedFinal"])
        return {**sample, "output": output, "parsedFinal": parsed, "correct": correct,
                "latencyMs": round(elapsed, 3), "outputTokens": tokens,
                "possiblyTruncated": tokens >= MAX_TOKENS, "error": None,
                "renderedPromptSha256": base.sha256(prompt_bytes),
                "renderedPromptTokenCount": len(rendered) if isinstance(rendered, list) else len(tokenizer.encode(rendered))}
    except Exception as exc:
        return {**sample, "output": "", "parsedFinal": None, "correct": False,
                "latencyMs": round((time.perf_counter() - started) * 1000, 3), "outputTokens": 0,
                "possiblyTruncated": None, "error": {"type": type(exc).__name__, "message": "Actual local generation failed; no rescue parser or fallback provider used."},
                "renderedPromptSha256": base.sha256(prompt_bytes),
                "renderedPromptTokenCount": len(rendered) if isinstance(rendered, list) else len(tokenizer.encode(rendered))}


def summarize(samples: list[dict]) -> dict:
    count = len(samples)
    result = {"name": "GSM8K answer check", "sampleCount": count, "samples": samples,
              "correct": sum(sample["correct"] for sample in samples)}
    result["accuracyPercent"] = round(result["correct"] / count * 100, 2) if count else None
    result["ci95"] = base.wilson95(result["correct"], count) if count else None
    result["latencySummary"] = base.latency_summary([sample["latencyMs"] for sample in samples if sample["error"] is None])
    base.add_quality_diagnostics(result)
    return result


def memory_metadata(mx) -> dict:
    result = {"peakProcessRssBytes": base.rss_bytes(),
              "processRssDefinition": "OS ru_maxrss whole-process high-water mark; not model weights or total unified-memory consumption."}
    try:
        mx.synchronize()
        result["mlxPeakAllocatedBytes"] = int(mx.get_peak_memory())
        result["mlxActiveAllocatedBytes"] = int(mx.get_active_memory())
        result["mlxCacheAllocatedBytes"] = int(mx.get_cache_memory())
        result["mlxMemoryDefinition"] = "MLX allocator reported peak/active/cache bytes including Metal buffers in this process; overlaps process accounting and must not be added to RSS or treated as whole-machine use."
    except (AttributeError, RuntimeError):
        result["mlxPeakAllocatedBytes"] = None
    return result


def development() -> int:
    if DEV_OUTPUT.exists():
        raise RuntimeError("Development evidence already exists; do not overwrite an experiment after inspecting outcomes.")
    fixture = prepare_development()
    protected = immutable_evidence()
    report = {"schemaVersion": 1, "status": "running", "capturedAt": base.utc_now(),
              "model": {"id": MODEL, "label": "Qwen3 4B"}, "environment": base.environment_metadata(),
              "phase": "development", "fixtureSha256": file_sha(DEV_FIXTURE),
              "fixture": {key: value for key, value in fixture.items() if key != "samples"},
              "immutableEvidenceSha256": protected, "profiles": [],
              "protocol": {"seed": SEED, "maxTokens": MAX_TOKENS, "thinkingEnabled": False,
                  "grading": "Unchanged strict benchmark_public.numeric_final; exact Decimal equality after final #### marker.",
                  "intervention": "Prompt placement, native hard nonthinking switch, and inference sampling only; no weight fine-tuning, no answer substitution, no grader rescue.",
                  "selectionPolicy": "Choose using development correct count first, then strict-format validity, then prefer deterministic simpler settings on ties. Root confirms before freezing.",
                  "independence": "No GSM8K test questions are used in development or profile selection."}}
    base.write_json(DEV_OUTPUT, report)
    for profile in [PROFILES[name] for name in ["archived-baseline", "explicit-format-greedy", "explicit-format-qwen"]]:
        provider, tokenizer, snapshot, revision, mx = initialize_runtime(profile)
        report["model"]["revision"] = revision
        started = time.perf_counter()
        provider.generate(model_id=str(snapshot), messages=[{"role": "user", "content": "Hello, please say hello briefly."}], max_tokens=24, temperature=0, enable_thinking=False)
        warmup = {"excluded": True, "responseMs": round((time.perf_counter() - started) * 1000, 3), "modelLoadMs": provider.runtime_stats()["lastModelLoadMs"]}
        samples = []
        entry = {"profile": profile, "warmup": warmup, "quality": summarize([])}
        report["profiles"].append(entry)
        for number, sample in enumerate(fixture["samples"], 1):
            measured = run_sample(provider, tokenizer, snapshot, profile, sample)
            samples.append(measured)
            entry["quality"] = summarize(samples)
            entry["quality"]["name"] = "Hand-authored development answer check"
            base.write_json(DEV_OUTPUT, report)
            print(f"{profile['id']}: {number}/8, {'correct' if measured['correct'] else 'incorrect'}, final={measured['parsedFinal']}, {measured['latencyMs']:.1f} ms", flush=True)
        entry["memory"] = memory_metadata(mx)
        print(json.dumps({"profile": profile["id"], "correct": entry["quality"]["correct"], "malformedFinalCount": entry["quality"]["malformedFinalCount"]}), flush=True)
        provider.unload_models()
        del provider, tokenizer
        import gc
        gc.collect()
        mx.clear_cache()
    report["status"] = "completed"
    report["completedAt"] = base.utc_now()
    if immutable_evidence() != protected:
        raise RuntimeError("Original evidence hashes changed unexpectedly.")
    base.write_json(DEV_OUTPUT, report)
    return 0


def final_development_candidate() -> int:
    """Append the last authorized candidate without replacing earlier outcomes."""
    if PROFILE_FIXTURE.exists() or HOLDOUT_FIXTURE.exists():
        raise RuntimeError("No further development is allowed after profile freeze or holdout preparation.")
    report = json.loads(DEV_OUTPUT.read_text())
    profile = PROFILES["literal-final-greedy"]
    if any(entry["profile"]["id"] == profile["id"] for entry in report["profiles"]):
        raise RuntimeError("The final development candidate is already recorded.")
    fixture = json.loads(DEV_FIXTURE.read_text())
    protected = immutable_evidence()
    provider, tokenizer, snapshot, revision, mx = initialize_runtime(profile)
    started = time.perf_counter()
    provider.generate(model_id=str(snapshot), messages=[{"role": "user", "content": "Hello, please say hello briefly."}], max_tokens=24, temperature=0, enable_thinking=False)
    entry = {"profile": profile, "capturedAt": base.utc_now(),
             "warmup": {"excluded": True, "responseMs": round((time.perf_counter() - started) * 1000, 3), "modelLoadMs": provider.runtime_stats()["lastModelLoadMs"]},
             "quality": summarize([])}
    report["profiles"].append(entry)
    report["status"] = "running"
    samples = []
    for number, sample in enumerate(fixture["samples"], 1):
        measured = run_sample(provider, tokenizer, snapshot, profile, sample)
        samples.append(measured)
        entry["quality"] = summarize(samples)
        entry["quality"]["name"] = "Hand-authored development answer check"
        base.write_json(DEV_OUTPUT, report)
        print(f"{profile['id']}: {number}/8, {'correct' if measured['correct'] else 'incorrect'}, final={measured['parsedFinal']}, {measured['latencyMs']:.1f} ms", flush=True)
    entry["memory"] = memory_metadata(mx)
    entry["completedAt"] = base.utc_now()
    report["status"] = "completed"
    report["completedAt"] = base.utc_now()
    report["protocol"]["finalCandidatePolicy"] = "One final literal-answer-line candidate authorized before profile freeze; choose by development correct count, retaining explicit-format-greedy with visible working on ties; no further candidates."
    if immutable_evidence() != protected:
        raise RuntimeError("Original evidence changed unexpectedly.")
    base.write_json(DEV_OUTPUT, report)
    print(json.dumps({"profile": profile["id"], "correct": entry["quality"]["correct"], "malformedFinalCount": entry["quality"]["malformedFinalCount"]}), flush=True)
    return 0


def freeze(profile_id: str) -> int:
    if PROFILE_FIXTURE.exists():
        raise RuntimeError("Profile is already frozen; do not overwrite it after evaluation.")
    dev = json.loads(DEV_OUTPUT.read_text())
    if dev["status"] != "completed":
        raise RuntimeError("Complete development evidence before profile freeze.")
    entry = next(item for item in dev["profiles"] if item["profile"]["id"] == profile_id)
    result = {"schemaVersion": 1, "frozenAt": base.utc_now(), "profile": entry["profile"],
              "selectionDataset": "Eight independent hand-authored arithmetic development probes",
              "developmentEvidenceSha256": file_sha(DEV_OUTPUT),
              "developmentCorrect": entry["quality"]["correct"],
              "developmentFormatFailures": entry["quality"]["malformedFinalCount"],
              "intervention": "Application inference/prompt optimization; original pretrained quantized model weights unchanged.",
              "evaluationAccess": "Original 32-question pilot is a known regression set; the new disjoint holdout is prepared only after this freeze and was not used for profile selection.",
              "grading": "Original strict #### numeric parser unchanged.",
              "immutableEvidenceSha256": immutable_evidence()}
    base.write_json(PROFILE_FIXTURE, result)
    print(json.dumps({"frozenProfile": profile_id, "frozenAt": result["frozenAt"], "sha256": file_sha(PROFILE_FIXTURE)}), flush=True)
    return 0


def prepare_holdout() -> int:
    if not PROFILE_FIXTURE.exists():
        raise RuntimeError("Freeze the selected profile before creating or reading the holdout.")
    if HOLDOUT_FIXTURE.exists():
        raise RuntimeError("Holdout already exists; preserve it.")
    from urllib.request import Request, urlopen
    original = json.loads(base.FIXTURE.read_text())
    with urlopen(Request(original["sourceUrl"], headers={"User-Agent": "Emora-public-benchmark/1"}), timeout=45) as response:
        source = response.read()
    if base.sha256(source) != original["sourceSha256"]:
        raise RuntimeError("Pinned dataset bytes differ from the original published source hash.")
    rows = [json.loads(line) for line in source.decode().splitlines() if line.strip()]
    original_indices = set(original["rowIndices"])
    eligible = [index for index in range(len(rows)) if index not in original_indices]
    indices = sorted(random.Random(2731).sample(eligible, 32))
    samples = [{"rowIndex": index, "question": rows[index]["question"], "expectedFinal": base.numeric_final(rows[index]["answer"])} for index in indices]
    if any(sample["expectedFinal"] is None for sample in samples):
        raise RuntimeError("Holdout reference answer did not match the unchanged numeric parser.")
    result = {key: value for key, value in original.items() if key not in {"samples", "createdAt", "seed", "rowIndices", "sampling", "name"}}
    result.update(name="Disjoint GSM8K holdout after profile freeze", createdAt=base.utc_now(), seed=2731,
                  rowIndices=indices, sampling="Uniform sample without replacement using random.Random(2731).sample over the 1287 rows remaining after excluding the original 32; sorted zero-based indices.",
                  profileSha256=file_sha(PROFILE_FIXTURE), originalFixtureSha256=file_sha(base.FIXTURE),
                  profileFrozenAt=json.loads(PROFILE_FIXTURE.read_text())["frozenAt"],
                  projectTuning="Not used for development/profile selection; fixed before evaluation. Pretrained models may have seen GSM8K during their upstream training.", samples=samples)
    base.write_json(HOLDOUT_FIXTURE, result)
    print(json.dumps({"holdout": "scripts/fixtures/gsm8k-holdout-32-seed2731.json", "count": len(samples), "disjoint": not bool(set(indices) & original_indices)}), flush=True)
    return 0


def evaluate(profile_kind: str, split: str, output: Path) -> int:
    if output.exists():
        raise RuntimeError("Evaluation output already exists; do not replace recorded failures.")
    frozen = json.loads(PROFILE_FIXTURE.read_text())
    profile = frozen["profile"] if profile_kind == "improved" else PROFILES["archived-baseline"]
    fixture_path = base.FIXTURE if split == "regression" else HOLDOUT_FIXTURE
    fixture = json.loads(fixture_path.read_text())
    protected = immutable_evidence()
    production = profile_kind == "improved"
    provider, tokenizer, snapshot, revision, mx = initialize_runtime(profile, production=production)
    report = {"schemaVersion": 1, "status": "running", "capturedAt": base.utc_now(),
              "model": {"id": MODEL, "label": "Qwen3 4B", "revision": revision},
              "environment": base.environment_metadata(), "phase": "evaluation", "split": split,
              "condition": profile_kind, "profile": profile, "profileSha256": file_sha(PROFILE_FIXTURE),
              "profileFrozenAt": frozen["frozenAt"], "fixtureSha256": file_sha(fixture_path),
              "developmentEvidenceSha256": frozen["developmentEvidenceSha256"],
              "developmentEvidenceUrl": "/static/data/benchmarks/improvement-development.json",
              "dataset": {key: value for key, value in fixture.items() if key != "samples"},
              "immutableEvidenceSha256": protected,
              "protocol": {"seed": SEED, "maxTokens": MAX_TOKENS, "thinkingEnabled": False,
                  "provider": "app.services.local_mlx_chat.LocalMLXChatProvider",
                  "productionApi": production,
                  "providerSourceSha256": file_sha(ROOT / "app/services/local_mlx_chat.py"),
                  "scriptSha256": file_sha(Path(__file__)),
                  "grading": "Same benchmark_public.numeric_final and normalized Decimal exact match; no rescue parser or output alteration.",
                  "tokenCountDefinition": "Cleaned visible response re-tokenized; generator stop reason is unavailable.",
                  "truncationDefinition": "Visible retokenized count reaching512 is a possible truncation flag; absence does not guarantee completion.",
                  "intervention": "Application inference/prompt optimization only; no fine-tuned weights or training on these evaluation rows.",
                  "randomSequence": "MLX and Python seed1729 reset after excluded warmup, immediately before measured evaluation samples.",
                  "regressionUse": "The original32 is a tuning diagnostic / previously inspected regression set, not independent validation.",
                  "limitations": ["32 questions per split; not full GSM8K or overall intelligence.", "Regression set is known; disjoint holdout was not used for project profile selection.", "Dataset may be in pretrained-model training data.", "Single seed, one response per condition/question; confidence intervals reflect sampling only.", "Local timings are not an isolated physical-device, concurrent-load, or production benchmark."]},
              "quality": summarize([])}
    base.write_json(output, report)
    started = time.perf_counter()
    provider.generate(model_id=str(snapshot), messages=[{"role": "user", "content": "Hello. Say hello briefly."}], max_tokens=24, temperature=0, enable_thinking=False)
    report["warmup"] = {"excluded": True, "responseMs": round((time.perf_counter() - started) * 1000, 3), "modelLoadMs": provider.runtime_stats()["lastModelLoadMs"]}
    # Restart the declared random sequence after the excluded warm-up.
    mx.random.seed(SEED)
    random.seed(SEED)
    samples = []
    for number, sample in enumerate(fixture["samples"], 1):
        measured = run_sample(provider, tokenizer, snapshot, profile, sample, production=production)
        samples.append(measured)
        report["quality"] = summarize(samples)
        report["memory"] = memory_metadata(mx)
        base.write_json(output, report)
        print(f"{profile_kind}/{split}: {number}/32, {'correct' if measured['correct'] else 'incorrect'}, final={measured['parsedFinal']}, {measured['latencyMs']:.1f} ms", flush=True)
    report["status"] = "completed"
    report["completedAt"] = base.utc_now()
    report["memory"] = memory_metadata(mx)
    if immutable_evidence() != protected:
        raise RuntimeError("Original evidence hashes changed unexpectedly.")
    base.write_json(output, report)
    print(json.dumps({"condition": profile_kind, "split": split, **{key: report['quality'][key] for key in ["correct", "accuracyPercent", "malformedFinalCount", "numericMismatchCount"]}}), flush=True)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=["development", "development-final", "freeze", "prepare-holdout", "evaluate"])
    parser.add_argument("--profile", choices=list(PROFILES))
    parser.add_argument("--condition", choices=["baseline", "improved"])
    parser.add_argument("--split", choices=["regression", "holdout"])
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.phase == "development":
        return development()
    if args.phase == "development-final":
        return final_development_candidate()
    if args.phase == "freeze":
        if not args.profile:
            parser.error("Freeze needs --profile after development selection confirmation.")
        return freeze(args.profile)
    if args.phase == "prepare-holdout":
        return prepare_holdout()
    if not args.condition or not args.split or not args.output:
        parser.error("Evaluate needs --condition, --split, and --output.")
    return evaluate(args.condition, args.split, args.output)


if __name__ == "__main__":
    raise SystemExit(main())
