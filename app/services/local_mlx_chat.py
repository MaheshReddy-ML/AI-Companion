"""Local Qwen chat runtime for Apple Silicon.

The model is intentionally loaded on the first chat request instead of during
FastAPI startup.  Hugging Face keeps the downloaded weights in its local cache;
the in-process cache below keeps those weights resident for every later request
until the server stops.  A failed load is never cached, so a completed download
or a corrected environment works on the next request (including after restart).
"""
from __future__ import annotations

import threading
import re
import time
import math
from typing import Any, Callable


class LocalMLXChatProvider:
    """Thread-safe, process-lifetime MLX-LM model cache."""

    def __init__(self) -> None:
        self._runtime: tuple[object, object, Callable[..., str], Callable[..., object]] | None = None
        self._model_id: str | None = None
        self._load_lock = threading.Lock()
        # MLX generation uses shared model state; serialize it rather than
        # allowing simultaneous requests to corrupt/overcommit that state.
        self._generate_lock = threading.Lock()
        self._stats_lock = threading.Lock()
        self._last_load_ms: float | None = None
        self._last_generation_ms: float | None = None
        self._last_output_tokens_approx: int | None = None
        self._generation_count = 0

    def _runtime_for(self, model_id: str) -> tuple[object, object, Callable[..., str], Callable[..., object]]:
        with self._load_lock:
            if self._runtime is not None and self._model_id == model_id:
                return self._runtime
            try:
                from huggingface_hub.utils import disable_progress_bars
                from mlx_lm import generate, load
                from mlx_lm.sample_utils import make_sampler
            except ImportError as exc:
                raise RuntimeError(
                    "Local MLX chat is not installed in the Python environment running the server. "
                    "Start Emora with `../.venv/bin/python -m uvicorn app.main:app --reload`, "
                    "or install requirements into that interpreter."
                ) from exc

            try:
                load_started = time.perf_counter()
                disable_progress_bars()
                model, tokenizer = load(model_id)
            except Exception as exc:
                raise RuntimeError(
                    f"Could not load local Qwen model '{model_id}'. The first run downloads it "
                    f"to the Hugging Face cache and can be retried safely: {exc}"
                ) from exc

            self._runtime = (model, tokenizer, generate, make_sampler)
            self._model_id = model_id
            with self._stats_lock:
                self._last_load_ms = round((time.perf_counter() - load_started) * 1000, 1)
            return self._runtime

    def generate(
        self,
        *,
        model_id: str,
        messages: list[dict[str, Any]],
        max_tokens: int,
        temperature: float,
        enable_thinking: bool = True,
        tools: list[dict[str, Any]] | None = None,
        top_p: float | None = None,
        top_k: int | None = None,
        min_p: float = 0.0,
        response_format_instruction: str | None = None,
        legacy_thinking_directive: bool = False,
    ) -> str:
        sampler_kwargs = self._sampler_kwargs(temperature, enable_thinking, top_p, top_k, min_p)
        model, tokenizer, generate, make_sampler = self._runtime_for(model_id)
        rendered = self._render_prompt(
            tokenizer, messages, enable_thinking, tools,
            response_format_instruction=response_format_instruction,
            legacy_thinking_directive=legacy_thinking_directive,
        )

        try:
            with self._generate_lock:
                generation_started = time.perf_counter()
                reply = generate(
                    model,
                    tokenizer,
                    prompt=rendered,
                    max_tokens=max_tokens,
                    sampler=make_sampler(**sampler_kwargs),
                    verbose=False,
                )
        except Exception as exc:
            raise RuntimeError(f"Local Qwen generation failed: {exc}") from exc

        text = re.sub(r"^\s*<think>.*?</think>\s*", "", str(reply or ""), count=1, flags=re.DOTALL).strip()
        if not text:
            raise RuntimeError("Local Qwen returned an empty response.")
        with self._stats_lock:
            self._last_generation_ms = round((time.perf_counter() - generation_started) * 1000, 1)
            self._last_output_tokens_approx = len(re.findall(r"\S+", text))
            self._generation_count += 1
        return text

    @staticmethod
    def _sampler_kwargs(temperature, enable_thinking, top_p, top_k, min_p):
        """Use Qwen's bounded sampling defaults; preserve explicit greedy runs.

        The official model card recommends top_p=.8 (non-thinking) or .95
        (thinking), top_k=20, and min_p=0. Callers keep control of temperature
        and may explicitly disable either filter with zero. No seed or output
        rewriting is imposed here.
        """
        try:
            temp = float(temperature)
        except (TypeError, ValueError) as exc:
            raise ValueError("temperature must be a finite non-negative number.") from exc
        if not math.isfinite(temp) or temp < 0:
            raise ValueError("temperature must be a finite non-negative number.")
        resolved_top_p = (0.0 if temp == 0 else .95 if enable_thinking else .8) if top_p is None else top_p
        resolved_top_k = (0 if temp == 0 else 20) if top_k is None else top_k
        for name, value in (("top_p", resolved_top_p), ("min_p", min_p)):
            if not isinstance(value, (int, float)) or isinstance(value, bool) or not math.isfinite(value) or not 0 <= value <= 1:
                raise ValueError(f"{name} must be a finite number between 0 and 1.")
        if not isinstance(resolved_top_k, int) or isinstance(resolved_top_k, bool) or resolved_top_k < 0:
            raise ValueError("top_k must be a non-negative integer.")
        return {"temp": temp, "top_p": resolved_top_p, "top_k": resolved_top_k, "min_p": min_p}

    def _render_prompt(
        self, tokenizer, messages, enable_thinking, tools=None, *,
        response_format_instruction=None, legacy_thinking_directive=False,
    ):
        # Current Qwen3 templates provide a hard thinking switch. Keep the soft
        # directive only for older templates (including the cached 1.7B) or an
        # explicitly requested historical benchmark replay.
        template = getattr(tokenizer, "chat_template", None)
        native_switch = isinstance(template, str) and "enable_thinking" in template

        def prompt_messages(soft_directive):
            copied = [dict(item) for item in messages]
            if response_format_instruction is not None:
                if not isinstance(response_format_instruction, str) or not response_format_instruction.strip():
                    raise ValueError("response_format_instruction must be a non-empty string.")
                user = next((item for item in reversed(copied) if item.get("role") == "user"), None)
                if user is None or not isinstance(user.get("content"), str):
                    raise ValueError("A response format instruction requires a text user message.")
                user["content"] = f"{user['content'].rstrip()}\n\n{response_format_instruction.strip()}"
            if soft_directive and copied and copied[-1].get("role") == "user":
                content = copied[-1].get("content", "")
                if not isinstance(content, str):
                    raise ValueError("The local Qwen chat prompt requires text content.")
                directive = "/think" if enable_thinking else "/no_think"
                copied[-1]["content"] = f"{content.rstrip()}\n{directive}"
            return copied

        rendered_messages = prompt_messages(legacy_thinking_directive or not native_switch)
        try:
            template_kwargs: dict[str, Any] = {"add_generation_prompt": True, "enable_thinking": enable_thinking}
            if tools:
                template_kwargs["tools"] = tools
            try:
                return tokenizer.apply_chat_template(rendered_messages, **template_kwargs)
            except TypeError:
                fallback_kwargs: dict[str, Any] = {"add_generation_prompt": True}
                if tools:
                    fallback_kwargs["tools"] = tools
                return tokenizer.apply_chat_template(prompt_messages(True), **fallback_kwargs)
        except Exception as exc:
            raise RuntimeError(f"Could not format the local Qwen chat prompt: {exc}") from exc

    def stream(
        self, *, model_id, messages, max_tokens, temperature, enable_thinking=True, tools=None,
        top_p=None, top_k=None, min_p=0.0, response_format_instruction=None,
        legacy_thinking_directive=False,
    ):
        sampler_kwargs = self._sampler_kwargs(temperature, enable_thinking, top_p, top_k, min_p)
        from mlx_lm import stream_generate
        model, tokenizer, _, make_sampler = self._runtime_for(model_id)
        rendered = self._render_prompt(
            tokenizer, messages, enable_thinking, tools,
            response_format_instruction=response_format_instruction,
            legacy_thinking_directive=legacy_thinking_directive,
        )
        with self._generate_lock:
            started = time.perf_counter()
            count = 0
            iterator = stream_generate(model, tokenizer, prompt=rendered, max_tokens=max_tokens, sampler=make_sampler(**sampler_kwargs))
            try:
                for response in iterator:
                    count += 1
                    yield response.text
            finally:
                iterator.close()
                with self._stats_lock:
                    self._last_generation_ms = round((time.perf_counter() - started) * 1000, 1)
                    self._last_output_tokens_approx = count
                    self._generation_count += 1

    def runtime_stats(self) -> dict[str, Any]:
        """Return coarse local runtime telemetry without exposing prompts or replies."""
        with self._stats_lock:
            return {
                "model": self._model_id,
                "loaded": self._runtime is not None,
                "lastModelLoadMs": self._last_load_ms,
                "lastGenerationMs": self._last_generation_ms,
                "lastOutputTokensApprox": self._last_output_tokens_approx,
                "generationCount": self._generation_count,
            }

    def unload_models(self) -> None:
        """Release the process-local model cache during graceful shutdown."""
        with self._load_lock:
            self._runtime = None
            self._model_id = None


local_mlx_chat = LocalMLXChatProvider()
