"""Opt-in model transports. No tools, credentials or URLs come from observations."""

import json
import os
import re
from hashlib import sha256
from urllib.parse import urlsplit

import httpx

LOCAL = {"127.0.0.1", "localhost", "::1", "host.docker.internal"}
CHAT = {
    "openai": "https://api.openai.com/v1/chat/completions",
    "groq": "https://api.groq.com/openai/v1/chat/completions",
    "openrouter": "https://openrouter.ai/api/v1/chat/completions",
    "azure": "",
    "openai-compatible": "",
}
SDK = {"gemini", "vertex", "bedrock", "langchain"}
LC_MODELS = {"ollama", "openai", "anthropic", "google_genai", "vertex"}


def configure(cfg, provider, model, url):
    if provider not in CHAT.keys() | SDK | {"ollama"}:
        raise ValueError("Unsupported model provider")
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._:/-]{0,255}", model):
        raise ValueError("Invalid model identifier")
    if provider in SDK:
        if url:
            raise ValueError("SDK providers do not use LLM_URL")
        if provider == "langchain":
            backend, _, name = model.partition(":")
            if backend not in LC_MODELS or not name:
                raise ValueError("Specify a supported LangChain backend:model")
    else:
        url = url or CHAT.get(provider) or (cfg.url if provider == "ollama" else "")
        parsed = urlsplit(url)
        host = parsed.hostname
        if (
            not host
            or parsed.username is not None
            or parsed.password is not None
            or parsed.query
            or parsed.fragment
            or "\\" in url
            or any(c.isspace() for c in url)
            or parsed.scheme not in ({"https", "http"} if host in LOCAL else {"https"})
        ):
            raise ValueError("Specify a trusted HTTPS model endpoint")
        if provider == "ollama":
            if parsed.path != "/api/chat" or host not in LOCAL | {
                os.getenv("LOCUS_APPROVED_OLLAMA_HOST")
            }:
                raise ValueError("Ollama host or path is not approved")
        elif not parsed.path.endswith("/chat/completions") or (
            url != CHAT[provider]
            and host not in LOCAL | {os.getenv("LOCUS_APPROVED_LLM_HOST")}
        ):
            raise ValueError("Chat completions endpoint is not approved")
    return cfg.model_copy(update={"provider": provider, "model": model, "url": url})


def identity(cfg):
    """Hosted APIs don't expose a weights digest. Bind replay to this deployment."""
    scope = [cfg.provider, cfg.model, cfg.url, cfg.num_ctx]
    if cfg.provider in {"vertex", "langchain"}:
        scope.extend(
            [os.getenv("GOOGLE_CLOUD_PROJECT"), os.getenv("GOOGLE_CLOUD_LOCATION")]
        )
    if cfg.provider == "bedrock":
        scope.append(os.getenv("AWS_REGION") or os.getenv("AWS_DEFAULT_REGION"))
    return sha256(json.dumps(scope).encode()).hexdigest()


def metadata(cfg):
    if cfg.provider == "ollama":
        return {"seed": cfg.seed, "think": False, "keep_alive": cfg.keep_alive}
    seeded = cfg.provider in {"gemini", "vertex"} or (
        cfg.provider == "langchain"
        and cfg.model.startswith(("vertex:", "google_genai:", "ollama:"))
    )
    return {
        "digest_kind": "deployment_config",
        "seed_sent": seeded,
        "context_limit": "operator",
    }


def wire_schema(schema):
    # Some structured-output APIs accept enum but not a single-value const.
    fields = {}
    for key, field in schema["properties"].items():
        values = field["enum"] if "enum" in field else [field["const"]]
        fields[key] = {"type": "string", "enum": values}
    return {
        "type": "object",
        "properties": fields,
        "required": list(fields),
        "additionalProperties": False,
    }


def _chat(cfg, messages, schema, limit, timeout):
    key = os.getenv("LLM_API_KEY")
    if not key and cfg.url == CHAT["openai"]:
        key = os.getenv("OPENAI_API_KEY")
    if not key and urlsplit(cfg.url).hostname not in LOCAL:
        raise ValueError("Missing LLM_API_KEY")
    headers = {"Authorization": "Bearer " + key} if key else {}
    if cfg.provider == "azure" and key:
        headers = {"api-key": key}
    body = {
        "model": cfg.model,
        "messages": messages,
        "temperature": 0,
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": "decision", "strict": True, "schema": schema},
        },
        "max_completion_tokens"
        if cfg.provider in {"openai", "azure", "groq"}
        else "max_tokens": limit,
    }
    with (
        httpx.Client(timeout=timeout, trust_env=False) as client,
        client.stream("POST", cfg.url, json=body, headers=headers) as response,
    ):
        response.raise_for_status()
        data = bytearray()
        for chunk in response.iter_bytes(65536):
            data.extend(chunk)
            if len(data) > 1024 * 1024:
                raise ValueError("Oversized model reply")
    obj = json.loads(data)
    (choice,) = obj["choices"]
    usage = obj["usage"]
    message = choice["message"]
    return (
        message["content"],
        usage["prompt_tokens"],
        usage["completion_tokens"],
        (
            choice["finish_reason"] == "stop"
            and not message.get("refusal")
            and not message.get("tool_calls")
        ),
    )


def _google(cfg, messages, schema, limit, timeout):
    from google import genai
    from google.genai import types

    options = types.HttpOptions(
        timeout=max(1, int(timeout * 1000)),
        retry_options=types.HttpRetryOptions(attempts=1),
    )
    args = (
        {
            "vertexai": True,
            "project": os.environ["GOOGLE_CLOUD_PROJECT"],
            "location": os.environ["GOOGLE_CLOUD_LOCATION"],
        }
        if cfg.provider == "vertex"
        else {"vertexai": False, "api_key": os.environ["GEMINI_API_KEY"]}
    )
    config = types.GenerateContentConfig(
        system_instruction=messages[0]["content"],
        temperature=0,
        seed=cfg.seed,
        response_mime_type="application/json",
        response_json_schema=schema,
        max_output_tokens=limit,
    )
    with genai.Client(http_options=options, **args) as client:
        response = client.models.generate_content(
            model=cfg.model,
            contents="\n".join(m["content"] for m in messages[1:]),
            config=config,
        )
    (choice,) = response.candidates
    usage = response.usage_metadata
    return (
        response.text,
        usage.prompt_token_count,
        usage.total_token_count - usage.prompt_token_count,
        choice.finish_reason == types.FinishReason.STOP,
    )


def _bedrock(cfg, messages, schema, limit, timeout):
    import boto3
    from botocore.config import Config

    config = Config(
        connect_timeout=min(timeout, 10),
        read_timeout=timeout,
        retries={"total_max_attempts": 1},
    )
    region = os.getenv("AWS_REGION") or os.environ["AWS_DEFAULT_REGION"]
    client = boto3.client("bedrock-runtime", region_name=region, config=config)
    try:
        reply = client.converse(
            modelId=cfg.model,
            system=[{"text": messages[0]["content"]}],
            messages=[
                {
                    "role": "user",
                    "content": [{"text": m["content"]} for m in messages[1:]],
                }
            ],
            inferenceConfig={"temperature": 0, "maxTokens": limit},
            outputConfig={
                "textFormat": {
                    "type": "json_schema",
                    "structure": {
                        "jsonSchema": {"name": "decision", "schema": json.dumps(schema)}
                    },
                }
            },
        )
    finally:
        client.close()
    (part,) = reply["output"]["message"]["content"]
    return (
        part["text"],
        reply["usage"]["inputTokens"],
        reply["usage"]["outputTokens"],
        reply["stopReason"] == "end_turn",
    )


def _langchain(cfg, messages, schema, limit, timeout):
    from langchain.chat_models import init_chat_model

    backend, model = cfg.model.split(":", 1)
    kwargs = {"timeout": timeout, "max_tokens": limit, "max_retries": 0}
    if backend == "ollama":
        kwargs = {
            "base_url": "http://127.0.0.1:11434",
            "num_ctx": cfg.num_ctx,
            "num_predict": limit,
            "seed": cfg.seed,
            "reasoning": False,
            "client_kwargs": {"timeout": timeout, "trust_env": False},
        }
    elif backend in {"vertex", "google_genai"}:
        kwargs.update(seed=cfg.seed, vertexai=backend == "vertex")
        if backend == "vertex":
            kwargs.update(
                project=os.environ["GOOGLE_CLOUD_PROJECT"],
                location=os.environ["GOOGLE_CLOUD_LOCATION"],
            )
        backend = "google_genai"
    chat = init_chat_model(model, model_provider=backend, temperature=0, **kwargs)
    result = chat.with_structured_output(
        {"title": "Decision", **schema}, method="json_schema", include_raw=True
    ).invoke(messages)
    raw = result["raw"]
    usage = raw.usage_metadata
    reason = (
        raw.response_metadata.get("finish_reason")
        or raw.response_metadata.get("stop_reason")
        or raw.response_metadata.get("done_reason")
    )
    valid = (
        not result.get("parsing_error")
        and not raw.tool_calls
        and reason in {"stop", "STOP", "end_turn"}
    )
    return (
        json.dumps(result["parsed"]),
        usage["input_tokens"],
        usage["output_tokens"],
        valid,
    )


def generate(cfg, payload, timeout):
    """Normalize only transport metadata. The shared decision schema is authoritative."""
    try:
        adapter = (
            _chat
            if cfg.provider in CHAT
            else {
                "vertex": _google,
                "gemini": _google,
                "bedrock": _bedrock,
                "langchain": _langchain,
            }[cfg.provider]
        )
        text, inputs, outputs, finished = adapter(
            cfg,
            payload["messages"],
            wire_schema(payload["format"]),
            payload["options"]["num_predict"],
            timeout,
        )
    except ImportError:
        raise ValueError("optional model SDK not installed") from None
    except Exception:  # noqa: BLE001 - redact all provider-specific exceptions
        # SDK exceptions and HTTP error bodies may contain prompts or credentials.
        raise ValueError("model connection or response failed") from None
    return {
        "message": {"content": text},
        "done": finished,
        "prompt_eval_count": inputs,
        "eval_count": outputs,
    }
