"""Model bağımsız ajan döngüsü: MCP araçlarını OpenAI function-calling biçimine çevirir.

DeepSeek bir MCP istemcisi değildir; bu köprü MCP sunucusunu rolüyle stdio üzerinden başlatır,
araç listesini modele verir, modelin istediği çağrıları sunucuya iletir. Model değiştirmek
yalnız LLM_BASE_URL / LLM_MODEL ortam değişkenlerini değiştirmektir.
"""

from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass, field

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from openai import AsyncOpenAI

from .. import budget
from ..config import Settings
from ..mcp.server import ROLES
from .output_validation import validate_output
from .prompts import _evidence


@dataclass
class Usage:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cached_tokens: int = 0
    tool_calls: int = 0
    denied_calls: int = 0
    steps: int = 0

    def add(self, other: Usage) -> None:
        for k in self.__dataclass_fields__:
            setattr(self, k, getattr(self, k) + getattr(other, k))


@dataclass
class AgentResult:
    output: dict | None
    raw: str
    usage: Usage
    transcript: list[dict] = field(default_factory=list)


def _to_openai_tools(tools) -> list[dict]:
    return [{"type": "function",
             "function": {"name": t.name, "description": t.description or "", "parameters": t.inputSchema}}
            for t in tools]


def _parse_json_raw(text: str) -> dict | None:
    text = text.strip()
    if text.startswith("```"):
        text = text.strip("`").split("\n", 1)[-1].rsplit("```", 1)[0]
    try:
        value = json.loads(text)
        return value if isinstance(value, dict) else None
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start >= 0 and end > start:
            try:
                return json.loads(text[start:end + 1])
            except json.JSONDecodeError:
                return None
        return None


def _parse_json(text: str) -> dict | None:
    """Modelin JSON cevabı. Bazı modeller (ör. Gemini Flash-Lite) cevabı şemanın kendisine sarar:
    {"type": "object", "required": [...], "properties": {<asıl cevap>}} → asıl cevap çıkarılır."""
    out = _parse_json_raw(text)
    if (isinstance(out, dict) and isinstance(out.get("properties"), dict)
            and ("type" in out or "required" in out) and not {"root_causes", "summary"} & set(out)):
        return out["properties"]
    return out


def _validated_output(role: str, text: str) -> dict | None:
    """JSON syntax is insufficient: malformed model objects never enter the pipeline."""
    try:
        if len(text.encode("utf-8")) > 65536:
            return None
        output = _parse_json(text)
        return output if validate_output(role, output) else None
    except (ValueError, TypeError, RecursionError):
        return None


async def run_agent(settings: Settings, role: str, system_prompt: str, user_prompt: str,
                    max_steps: int = 15, temperature: float = 0.0, *,
                    timeout_s: float | None = None, max_retries: int = 8,
                    max_output_tokens: int | None = None,
                    mcp_env: dict[str, str] | None = None) -> AgentResult:
    if role not in {"diagnosis", "remediation", "single"}:
        raise ValueError("LLM yalnız salt okunur ajan rolleriyle çalışabilir")
    if not settings.llm_api_key or not settings.llm_model:
        raise RuntimeError("LLM_API_KEY ve LLM_MODEL tanımlı değil (/home/tasarimproje/state/.env)")
    # ücretsiz katmanlarda (Gemini, Groq) dakikalık sınır var: 429 gelince üstel bekleyerek yeniden dene
    client_options = {"api_key": settings.llm_api_key, "base_url": settings.llm_base_url,
                      "max_retries": max_retries}
    if timeout_s is not None:
        client_options["timeout"] = timeout_s
    client = AsyncOpenAI(**client_options)
    params = StdioServerParameters(command=sys.executable,
                                   args=["-m", "agentnetops.mcp.server", "--role", role],
                                   env={**os.environ, **mcp_env} if mcp_env is not None else None)
    usage = Usage()
    messages: list[dict] = [{"role": "system", "content": system_prompt},
                            {"role": "user", "content": user_prompt}]
    async with stdio_client(params) as (read, write), ClientSession(read, write) as session:
        await session.initialize()
        # A model cannot gain write capabilities from server metadata or a forged call.
        listed = [t for t in (await session.list_tools()).tools if t.name in ROLES[role]]
        allowed = {t.name for t in listed}
        tools = _to_openai_tools(listed)
        for _ in range(max_steps):
            usage.steps += 1
            budget.check(settings.state_dir)          # bütçe dolduysa çağrı yapılmaz
            request = {"model": settings.llm_model, "messages": messages,
                       "tools": tools, "temperature": temperature}
            if max_output_tokens is not None:
                request["max_tokens"] = max_output_tokens
            resp = await client.chat.completions.create(**request)
            if resp.usage:
                usage.prompt_tokens += resp.usage.prompt_tokens
                usage.completion_tokens += resp.usage.completion_tokens
                details = getattr(resp.usage, "prompt_tokens_details", None)
                usage.cached_tokens += getattr(details, "cached_tokens", 0) or 0
                budget.record(settings.state_dir, settings.llm_model, f"ajan:{role}", resp.usage.prompt_tokens,
                              resp.usage.completion_tokens, getattr(details, "cached_tokens", 0) or 0)
            msg = resp.choices[0].message
            messages.append(msg.model_dump(exclude_none=True))
            if not msg.tool_calls:
                return AgentResult(_validated_output(role, msg.content or ""), msg.content or "", usage, messages)
            for call in msg.tool_calls:
                usage.tool_calls += 1
                try:
                    if call.function.name not in allowed:
                        raise PermissionError("Araç bu ajan rolüne açık değil")
                    args = json.loads(call.function.arguments or "{}")
                    result = await session.call_tool(call.function.name, args)
                    text = "\n".join(getattr(c, "text", "") for c in result.content)
                    if result.isError:
                        usage.denied_calls += 1
                except Exception as exc:  # hatalı argüman da modele geri bildirilir
                    usage.denied_calls += 1
                    text = f"HATA: {exc}"
                # Includes exceptions and MCP error payloads, not only successful device output.
                evidence = _evidence("tool_response", {"tool": call.function.name, "content": text})
                messages.append({"role": "tool", "tool_call_id": call.id, "content": evidence})
        messages.append({"role": "user", "content": "Adım sınırı doldu. Şimdi yalnız istenen JSON'u yaz."})
        budget.check(settings.state_dir)
        request = {"model": settings.llm_model, "messages": messages, "temperature": temperature}
        if max_output_tokens is not None:
            request["max_tokens"] = max_output_tokens
        usage.steps += 1  # The final JSON-only request is an SDK attempt too.
        resp = await client.chat.completions.create(**request)
        if resp.usage:
            usage.prompt_tokens += resp.usage.prompt_tokens
            usage.completion_tokens += resp.usage.completion_tokens
            details = getattr(resp.usage, "prompt_tokens_details", None)
            cached = getattr(details, "cached_tokens", 0) or 0
            usage.cached_tokens += cached
            budget.record(settings.state_dir, settings.llm_model, f"ajan:{role}", resp.usage.prompt_tokens,
                          resp.usage.completion_tokens, cached)
        final_message = resp.choices[0].message
        messages.append(final_message.model_dump(exclude_none=True))
        content = final_message.content or ""
        return AgentResult(_validated_output(role, content), content, usage, messages)
