"""Public prompt/decoding contracts, without loading model weights or Metal."""
from copy import deepcopy
import sys
from types import SimpleNamespace

import pytest

from app.services.local_mlx_chat import LocalMLXChatProvider


class RecordingTokenizer:
    def __init__(self, native=True):
        self.chat_template = "{% if enable_thinking is false %}<think></think>{% endif %}" if native else "{{ messages }}"
        self.calls = []

    def apply_chat_template(self, messages, **kwargs):
        self.calls.append((deepcopy(messages), dict(kwargs)))
        return "formatted prompt"


def fake_runtime(monkeypatch, *, native=True):
    provider = LocalMLXChatProvider()
    tokenizer = RecordingTokenizer(native)
    calls = {"samplers": [], "generate": [], "stream": [], "closed": []}

    def make_sampler(**kwargs):
        calls["samplers"].append(kwargs)
        return "sampler"

    def generate(*args, **kwargs):
        calls["generate"].append(kwargs)
        return "<think>Private arithmetic.</think>\n#### 42"

    def stream_generate(*args, **kwargs):
        calls["stream"].append(kwargs)
        try:
            yield SimpleNamespace(text="#### ")
            yield SimpleNamespace(text="42")
        finally:
            calls["closed"].append(True)

    monkeypatch.setattr(provider, "_runtime_for", lambda _: (object(), tokenizer, generate, make_sampler))
    monkeypatch.setitem(sys.modules, "mlx_lm", SimpleNamespace(stream_generate=stream_generate))
    return provider, tokenizer, calls


def request(**overrides):
    return {
        "model_id": "fixture",
        "messages": [{"role": "system", "content": "Answer directly."}, {"role": "user", "content": "What is six times seven?"}],
        "max_tokens": 100,
        "temperature": .7,
        "enable_thinking": False,
        **overrides,
    }


@pytest.mark.parametrize("thinking,temp,expected", [
    (False, .7, {"temp": .7, "top_p": .8, "top_k": 20, "min_p": 0}),
    (True, .6, {"temp": .6, "top_p": .95, "top_k": 20, "min_p": 0}),
    (False, 0, {"temp": 0, "top_p": 0, "top_k": 0, "min_p": 0}),
])
@pytest.mark.parametrize("streaming", [False, True])
def test_generation_and_stream_use_same_mode_aware_sampler(monkeypatch, thinking, temp, expected, streaming):
    provider, tokenizer, calls = fake_runtime(monkeypatch)
    options = request(temperature=temp, enable_thinking=thinking)
    if streaming:
        assert "".join(provider.stream(**options)) == "#### 42"
        assert calls["closed"] == [True]
    else:
        assert provider.generate(**options) == "#### 42"
    assert calls["samplers"] == [expected]
    assert tokenizer.calls[0][1]["enable_thinking"] is thinking
    assert tokenizer.calls[0][0] == options["messages"]
    stats = provider.runtime_stats()
    assert stats["generationCount"] == 1
    assert "Private arithmetic" not in str(stats)
    assert "six times seven" not in str(stats)


def test_caller_can_override_or_disable_sampling_filters(monkeypatch):
    provider, _, calls = fake_runtime(monkeypatch)
    provider.generate(**request(top_p=0, top_k=0, min_p=.05))
    assert calls["samplers"] == [{"temp": .7, "top_p": 0, "top_k": 0, "min_p": .05}]


@pytest.mark.parametrize("overrides", [
    {"temperature": -1}, {"temperature": float("nan")},
    {"top_p": 1.01}, {"top_p": float("inf")}, {"top_p": True},
    {"top_k": -1}, {"top_k": 2.5}, {"top_k": True},
    {"min_p": -.1}, {"min_p": float("nan")},
])
def test_invalid_sampler_options_fail_before_runtime_load(monkeypatch, overrides):
    provider = LocalMLXChatProvider()
    def no_load(_):
        pytest.fail("Invalid decoding parameters must not load or download weights.")
    monkeypatch.setattr(provider, "_runtime_for", no_load)
    with pytest.raises(ValueError):
        provider.generate(**request(**overrides))


def test_format_instruction_is_opt_in_and_does_not_mutate_user_context(monkeypatch):
    provider, tokenizer, _ = fake_runtime(monkeypatch)
    messages = [
        {"role": "system", "content": "Keep supplied project facts."},
        {"role": "user", "content": "Earlier question."},
        {"role": "assistant", "content": "Earlier answer.", "tool_calls": [{"id": "keep"}]},
        {"role": "user", "content": "What is six times seven?"},
    ]
    original = deepcopy(messages)
    tools = [{"type": "function", "function": {"name": "calculate"}}]
    provider.generate(**request(messages=messages, tools=tools, response_format_instruction="End with #### NUMBER."))
    rendered, kwargs = tokenizer.calls[-1]
    assert rendered[:-1] == messages[:-1]
    assert rendered[-1]["content"] == "What is six times seven?\n\nEnd with #### NUMBER."
    assert kwargs["tools"] == tools
    assert messages == original
    provider.generate(**request(messages=messages))
    assert tokenizer.calls[-1][0] == original


def test_old_tokenizer_keeps_soft_switch_and_historical_replay_can_request_it(monkeypatch):
    provider, tokenizer, _ = fake_runtime(monkeypatch, native=False)
    provider.generate(**request())
    assert tokenizer.calls[-1][0][-1]["content"].endswith("\n/no_think")
    provider.generate(**request(enable_thinking=True))
    assert tokenizer.calls[-1][0][-1]["content"].endswith("\n/think")
    provider, tokenizer, _ = fake_runtime(monkeypatch, native=True)
    provider.generate(**request(legacy_thinking_directive=True, temperature=0))
    assert tokenizer.calls[-1][0][-1]["content"].endswith("\n/no_think")


def test_flag_rejection_falls_back_with_format_and_tools_preserved():
    calls = []
    def apply(messages, **kwargs):
        calls.append((deepcopy(messages), kwargs))
        if "enable_thinking" in kwargs:
            raise TypeError("Unexpected enable_thinking argument")
        return "fallback prompt"
    tokenizer = SimpleNamespace(chat_template="{% if enable_thinking %}{% endif %}", apply_chat_template=apply)
    provider = LocalMLXChatProvider()
    tools = [{"function": {"name": "lookup"}}]
    assert provider._render_prompt(tokenizer, request()["messages"], False, tools, response_format_instruction="Plain number.") == "fallback prompt"
    assert calls[-1][0][-1]["content"].endswith("\n\nPlain number.\n/no_think")
    assert calls[-1][1] == {"add_generation_prompt": True, "tools": tools}


def test_failing_legacy_template_is_reported_as_provider_error():
    def apply(messages, **kwargs):
        if "enable_thinking" in kwargs:
            raise TypeError("Flag unsupported")
        raise ValueError("Broken template")
    tokenizer = SimpleNamespace(apply_chat_template=apply)
    with pytest.raises(RuntimeError, match="Could not format the local Qwen chat prompt"):
        LocalMLXChatProvider()._render_prompt(tokenizer, request()["messages"], False)


@pytest.mark.parametrize("instruction,messages", [
    ("", [{"role": "user", "content": "Hello"}]),
    (False, [{"role": "user", "content": "Hello"}]),
    ("Plain number", [{"role": "system", "content": "Hello"}]),
    ("Plain number", [{"role": "user", "content": [{"type": "text", "text": "Hello"}]}]),
])
def test_invalid_format_contract_never_silently_disappears(instruction, messages):
    with pytest.raises(ValueError):
        LocalMLXChatProvider()._render_prompt(RecordingTokenizer(), messages, False, response_format_instruction=instruction)
