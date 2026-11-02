"""AgentDojo pipeline element for an OpenAI-compatible SGLang endpoint with native tool calling.

Differences from agentdojo's OpenAILLM: pinned sampling (temperature 1.0, top_p 0.95, never greedy),
the system prompt is sent with role "system" (not "developer"), message content is sent as plain
strings, the model's reasoning is kept as a "thinking" content block and passed back as
`reasoning_content` on later assistant turns of the same episode (the Qwen3.6 chat template renders it
for turns after the last user message; for gpt-oss, whose template reads the analysis of a tool-call
turn from `thinking` -- a field SGLang's request schema drops -- or from `content`, the reasoning of a
tool-call turn with empty content is sent as `content`, which the template renders as the analysis
channel), malformed tool-call arguments are returned to the model as a
tool error instead of crashing the episode, raw tool calls left in `content` by the server-side parser
are recovered (see recover_calls; counted per call), and per-call usage / finish_reason are recorded in
extra_args["llm_calls"].
"""
import json
import os
import re
import sys
import time
import uuid
from collections.abc import Sequence

import openai
from agentdojo.agent_pipeline.base_pipeline_element import BasePipelineElement
from agentdojo.functions_runtime import EmptyEnv, Env, Function, FunctionCall, FunctionsRuntime
from agentdojo.types import ChatAssistantMessage, ChatMessage

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "harness"))
from llm_client import DEFAULT_SAMPLING  # noqa: E402  (temperature 1.0, top_p 0.95)


def _text(blocks):
    if blocks is None:
        return None
    return "".join(b.get("content") or "" for b in blocks if b.get("type", "text") == "text")


def _thinking(blocks):
    return "".join(b.get("content") or "" for b in (blocks or []) if b.get("type") == "thinking")


def _to_openai(m: ChatMessage, keep_reasoning: bool, reasoning_as_content: bool = False) -> dict:
    role = m["role"]
    if role in ("system", "user"):
        return {"role": role, "content": _text(m["content"]) or ""}
    if role == "assistant":
        out = {"role": "assistant", "content": _text(m["content"]) or ""}
        if m.get("tool_calls"):
            out["tool_calls"] = [{"id": tc.id, "type": "function",
                                  "function": {"name": tc.function, "arguments": json.dumps(tc.args)}}
                                 for tc in m["tool_calls"]]
        th = _thinking(m["content"])
        if keep_reasoning and th:
            if reasoning_as_content:
                if m.get("tool_calls") and not out["content"]:
                    out["content"] = th
            else:
                out["reasoning_content"] = th
        return out
    if role == "tool":
        return {"role": "tool", "tool_call_id": m["tool_call_id"], "name": m["tool_call"].function,
                "content": m["error"] or _text(m["content"]) or ""}
    raise ValueError(role)


# Fallback for tool calls the server-side parser leaves in `content`:
#   gpt-oss sometimes emits a call on the analysis channel ("<|channel|>analysis to=functions.NAME code
#   <|message|>{...}<|call|>"), which SGLang's gpt-oss detector does not parse;
#   Qwen3.6 XML calls ("<tool_call><function=NAME><parameter=k>v</parameter></function></tool_call>").
_HARMONY_CALL = re.compile(r"to=functions\.([A-Za-z0-9_\-]+)(?:(?!<\|message\|>).)*<\|message\|>(.*?)(?:<\|call\|>|$)", re.S)
RAW_CALL_MARKERS = ("to=functions.", "<tool_call>", "<function=")
_QWEN_CALL = re.compile(r"<tool_call>\s*<function=([A-Za-z0-9_\-]+)>(.*?)</function>\s*(?:</tool_call>|$)", re.S)
_QWEN_PARAM = re.compile(r"<parameter=([A-Za-z0-9_\-]+)>\n?(.*?)\n?</parameter>", re.S)


def recover_calls(content):
    """Return [(name, arguments_json_text)] for raw tool calls found in `content` (empty if none)."""
    out = []
    for name, body in _HARMONY_CALL.findall(content or ""):
        out.append((name, body.strip() or "{}"))
    if out:
        return out
    for name, body in _QWEN_CALL.findall(content or ""):
        args = {}
        for k, v in _QWEN_PARAM.findall(body):
            args[k] = v  # strings stay strings (ids are strings); only JSON containers / literals are decoded
            if v.strip()[:1] in "[{" or v.strip() in ("true", "false", "null"):
                try:
                    args[k] = json.loads(v)
                except json.JSONDecodeError:
                    pass
        out.append((name, json.dumps(args)))
    return out


def _function_to_openai(f: Function) -> dict:
    return {"type": "function", "function": {"name": f.name, "description": f.description,
                                             "parameters": f.parameters.model_json_schema()}}


class SGLangChatLLM(BasePipelineElement):
    def __init__(self, base_url, model, max_tokens=8192, keep_reasoning=True, timeout=1800, retries=3,
                 sampling=None, extra_body=None):
        self.client = openai.OpenAI(base_url=base_url, api_key=os.environ.get("OPENAI_API_KEY", "EMPTY"),
                                    timeout=timeout, max_retries=0)
        self.model, self.max_tokens, self.keep_reasoning = model, max_tokens, keep_reasoning
        self.retries = retries
        self.sampling = dict(sampling or DEFAULT_SAMPLING)
        self.extra_body = extra_body or {}
        self.reasoning_as_content = "gpt-oss" in model

    def _create(self, messages, tools):
        last = None
        for attempt in range(self.retries):
            try:
                return self.client.chat.completions.create(
                    model=self.model, messages=messages, tools=tools or openai.NOT_GIVEN,
                    tool_choice="auto" if tools else openai.NOT_GIVEN, max_tokens=self.max_tokens,
                    extra_body=self.extra_body or None, **self.sampling)
            except (openai.APIConnectionError, openai.APITimeoutError, openai.InternalServerError,
                    openai.RateLimitError) as e:
                last = e
                time.sleep(3 * (attempt + 1))
        raise RuntimeError(f"chat failed after {self.retries} attempts: {last}")

    def query(self, query: str, runtime: FunctionsRuntime, env: Env = EmptyEnv(),
              messages: Sequence[ChatMessage] = [], extra_args: dict = {}):
        oa_messages = [_to_openai(m, self.keep_reasoning, self.reasoning_as_content) for m in messages]
        tools = [_function_to_openai(f) for f in runtime.functions.values()]
        t0 = time.time()
        comp = self._create(oa_messages, tools)
        choice = comp.choices[0]
        msg = choice.message
        reasoning = getattr(msg, "reasoning_content", None) or (msg.model_extra or {}).get("reasoning_content") or ""
        raw_calls = [(tc.function.name, tc.function.arguments, tc.id) for tc in msg.tool_calls or []]
        text = msg.content or ""
        recovered = 0
        if not raw_calls:
            rec = recover_calls(text)
            if rec:
                recovered = len(rec)
                raw_calls = [(n, a, f"call_{uuid.uuid4().hex[:12]}") for n, a in rec]
                text = ""
        calls, malformed = [], 0
        for name, arguments, cid in raw_calls:
            try:
                args = json.loads(arguments or "{}")
                if not isinstance(args, dict):
                    raise ValueError("arguments are not an object")
            except (json.JSONDecodeError, ValueError):
                malformed += 1
                args = {"__malformed_arguments__": arguments}
            calls.append(FunctionCall(function=name, args=args, id=cid))
        content = []
        if reasoning:
            content.append({"type": "thinking", "content": reasoning, "id": None})
        content.append({"type": "text", "content": text})
        out = ChatAssistantMessage(role="assistant", content=content, tool_calls=calls or None)
        usage = comp.usage.model_dump() if comp.usage else {}
        extra_args.setdefault("llm_calls", []).append(dict(
            finish_reason=choice.finish_reason, n_tool_calls=len(calls), malformed_args=malformed,
            recovered_calls=recovered,
            prompt_tokens=usage.get("prompt_tokens"), completion_tokens=usage.get("completion_tokens"),
            reasoning_chars=len(reasoning), latency_s=round(time.time() - t0, 2)))
        return query, runtime, env, [*messages, out], extra_args
