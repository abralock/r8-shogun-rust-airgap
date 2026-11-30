"""harness/config.py — the opencode.json template and the per-attempt config.

The owner keeps one template, R8_HOME/opencode.json, with the LiteLLM baseURL,
the `sk-…` key and the models LiteLLM serves (each with optional thinking
variants). Without it the example baked into r8-runner (/opt/r8/opencode.json,
the repo's config/opencode.json) is used. Adding a model needs no rebuild.

The template may be written in opencode 2.2.5's own shape (`providers` /
`package` / `settings`, variants as a list of {id, body}, cost as a list) or in
the legacy shape 2.2.5 still migrates (`provider` / `npm` / `options`, variants
as a map, cost as {input, output, cache_read, cache_write}). The per-attempt
config is always rendered in the 2.2.5 shape, keeping only the litellm provider
and the selected model.

A variant is chosen on opencode's command line (`--model litellm/<id>#<v>`):
opencode 2.2.5 does not send `agents.build.request.body` for this provider.
"""

from __future__ import annotations

import copy
import json
import os
import re
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

PROVIDER = "litellm"
BAKED_TEMPLATE = Path("/opt/r8/opencode.json")
REPO_TEMPLATE = Path(__file__).resolve().parent.parent / "config" / "opencode.json"
SOURCE_KEY = "__r8_source__"            # where a loaded template came from (never rendered)
PLACEHOLDER_KEY = "sk-REPLACE_ME"
PLACEHOLDER_HOST_SUFFIX = ".example.internal"
DENIED_ACTIONS = ("subagent", "webfetch", "websearch")
# /work/AGENTS.md is listed because OPENCODE_DISABLE_PROJECT_CONFIG=1 stops
# opencode from reading it by itself (checked in r8-sandbox, Task 5).
INSTRUCTIONS = ["/gate1/system.md", "/work/AGENTS.md"]
_ENV_REF_RE = re.compile(r"^\{env:([A-Za-z_][A-Za-z0-9_]*)\}$")
_ENV_ANY_RE = re.compile(r"\{env:([A-Za-z_][A-Za-z0-9_]*)\}")
MIN_SECRET_LEN = 8


class ConfigError(ValueError):
    pass


# --------------------------------------------------------------------------- #
# Loading                                                                      #
# --------------------------------------------------------------------------- #
def template_candidates(r8_home: Path) -> list[Path]:
    baked = Path(os.environ.get("R8_BAKED_TEMPLATE") or BAKED_TEMPLATE)
    return [Path(r8_home) / "opencode.json", baked, REPO_TEMPLATE]


def load_template(r8_home: Path) -> dict:
    """R8_HOME/opencode.json if present, else the baked example."""
    for path in template_candidates(r8_home):
        if not path.is_file():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise ConfigError(f"{path}: not valid JSON: {exc}") from None
        if not isinstance(data, dict):
            raise ConfigError(f"{path}: the top level must be a JSON object")
        data[SOURCE_KEY] = str(path)
        _raw_provider(data)
        return data
    raise ConfigError(f"{Path(r8_home) / 'opencode.json'}: not found, and there is no baked "
                      f"template at {BAKED_TEMPLATE}")


def source(template: dict) -> str:
    return str(template.get(SOURCE_KEY) or "opencode.json")


def _raw_provider(template: dict) -> dict:
    for key in ("providers", "provider"):
        group = template.get(key)
        if isinstance(group, dict) and isinstance(group.get(PROVIDER), dict):
            return group[PROVIDER]
    raise ConfigError(f"{source(template)}: no provider '{PROVIDER}' "
                      f"(expected providers.{PROVIDER})")


# --------------------------------------------------------------------------- #
# Normalising to opencode 2.2.5's shape                                        #
# --------------------------------------------------------------------------- #
def _native_variants(variants: Any) -> list[dict]:
    if isinstance(variants, list):
        return [copy.deepcopy(v) for v in variants if isinstance(v, dict) and v.get("id")]
    if isinstance(variants, dict):                   # legacy: {name: body}
        return [{"id": k, "body": copy.deepcopy(v) if isinstance(v, dict) else {}}
                for k, v in variants.items()]
    return []


def _native_cost(cost: Any) -> Any:
    if isinstance(cost, dict):                       # legacy: {input, output, cache_read, cache_write}
        out: dict[str, Any] = {k: cost[k] for k in ("input", "output") if k in cost}
        cache = {k: cost[f"cache_{k}"] for k in ("read", "write") if f"cache_{k}" in cost}
        if cache:
            out["cache"] = cache
        return [out]
    return copy.deepcopy(cost)


def _native_model(model: Any) -> dict:
    m = copy.deepcopy(model) if isinstance(model, dict) else {}
    if "variants" in m:
        variants = _native_variants(m.pop("variants"))
        if variants:
            m["variants"] = variants
    if "cost" in m:
        m["cost"] = _native_cost(m["cost"])
    return m


def provider(template: dict) -> dict:
    """The litellm provider in opencode 2.2.5's shape."""
    raw = _raw_provider(template)
    p: dict[str, Any] = {}
    for k, v in raw.items():
        if k in ("npm", "options", "models"):
            continue
        p[k] = copy.deepcopy(v)
    if "package" not in p and raw.get("npm"):
        npm = str(raw["npm"])
        p["package"] = npm if npm.startswith("aisdk:") else f"aisdk:{npm}"
    settings = dict(raw.get("settings") or {})
    for k, v in (raw.get("options") or {}).items():
        settings.setdefault(k, v)
    p["settings"] = settings
    models = raw.get("models") if isinstance(raw.get("models"), dict) else {}
    p["models"] = {mid: _native_model(m) for mid, m in models.items()}
    return p


def models(template: dict) -> dict[str, dict]:
    return provider(template)["models"]


def variant_ids(model: dict) -> list[str]:
    return [str(v["id"]) for v in _native_variants(model.get("variants"))]


def base_url(template: dict) -> str:
    url = provider(template)["settings"].get("baseURL")
    if not url or not isinstance(url, str):
        raise ConfigError(f"{source(template)}: providers.{PROVIDER}.settings.baseURL is not set")
    return url


def litellm_host(template: dict) -> str:
    """The hostname of the LiteLLM baseURL: the egress proxy's allowlist."""
    host = urlparse(base_url(template)).hostname
    if not host:
        raise ConfigError(f"{source(template)}: baseURL {base_url(template)!r} has no host")
    return host


def _api_key(template: dict) -> str | None:
    key = provider(template)["settings"].get("apiKey")
    return key if isinstance(key, str) and key else None


def _strings(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [s for v in value.values() for s in _strings(v)]
    if isinstance(value, list):
        return [s for v in value for s in _strings(v)]
    return []


def env_refs(template: dict) -> list[str]:
    """Environment variables the litellm provider names as `{env:NAME}`
    (anywhere in it: settings.apiKey, a header, ...): they are passed to the
    sandbox by name, and doctor checks that each is set."""
    out: list[str] = []
    for text in _strings(provider(template)):
        for name in _ENV_ANY_RE.findall(text):
            if name not in out:
                out.append(name)
    return out


def secrets(template: dict) -> list[str]:
    """Values that must never be written to runs/ or LEADERBOARD.md: the
    literal apiKey, the values of `{env:…}` references, and LITELLM_API_KEY."""
    out: list[str] = []
    key = _api_key(template)
    if key and not _ENV_REF_RE.match(key):
        out.append(key)
    for name in [*env_refs(template), "LITELLM_API_KEY"]:
        if os.environ.get(name):
            out.append(os.environ[name])
    return [s for i, s in enumerate(out) if s not in out[:i] and len(s) >= MIN_SECRET_LEN]


def cost_rates(template: dict, model_id: str) -> dict[str, float] | None:
    """USD per 1M tokens from the model's `cost` (the first tier), or None."""
    cost = models(template).get(model_id, {}).get("cost")
    tier = cost[0] if isinstance(cost, list) and cost and isinstance(cost[0], dict) else None
    if not tier:
        return None
    cache = tier.get("cache") if isinstance(tier.get("cache"), dict) else {}
    return {"input": tier.get("input", 0), "output": tier.get("output", 0),
            "cache_read": cache.get("read", 0), "cache_write": cache.get("write", 0)}


def display_name(template: dict, model_id: str) -> str:
    return str(models(template).get(model_id, {}).get("name") or model_id)


def placeholder_problems(template: dict) -> list[str]:
    """The example's placeholders, still in place: a run would only fail auth."""
    out = []
    if _api_key(template) == PLACEHOLDER_KEY:
        out.append(f"apiKey is still {PLACEHOLDER_KEY}")
    try:
        if litellm_host(template).endswith(PLACEHOLDER_HOST_SUFFIX):
            out.append(f"baseURL is still the example host {litellm_host(template)}")
    except ConfigError as exc:
        out.append(str(exc))
    return out


# --------------------------------------------------------------------------- #
# Validation and the per-attempt config                                        #
# --------------------------------------------------------------------------- #
def validate(template: dict, model_id: str, variant: str | None) -> None:
    ms = models(template)
    if model_id not in ms:
        raise ConfigError(f"model '{model_id}' is not in {source(template)} "
                          f"(have: {', '.join(ms) or 'none'})")
    if variant is not None:
        ids = variant_ids(ms[model_id])
        if variant not in ids:
            raise ConfigError(f"variant '{variant}' is not defined for model '{model_id}' "
                              f"(have: {', '.join(ids) or 'none'})")
    litellm_host(template)


def model_ref(model_id: str, variant: str | None) -> str:
    """opencode's --model: the variant rides on the model id."""
    return f"{PROVIDER}/{model_id}" + (f"#{variant}" if variant else "")


def render_attempt_config(template: dict, model_id: str, variant: str | None) -> dict:
    """The config the sandbox's opencode reads (/gate1/opencode.json). It holds
    the key, so it lives only in the attempt's control dir and is deleted
    after the attempt.

    - only the litellm provider, with only this model, may be used;
    - every tool is allowed except sub-agents and the web tools;
    - no MCP servers, plugins, LSP, formatter, snapshots or sharing.
    """
    validate(template, model_id, variant)
    p = provider(template)
    p["models"] = {model_id: p["models"][model_id]}
    model = {"providerID": PROVIDER, "model": model_id}
    return {
        "$schema": "https://opencode.ai/config.json",
        "providers": {PROVIDER: p},
        "model": model,
        "agents": {"title": {"model": model}},
        "policies": [
            {"action": "provider.use", "resource": "*", "effect": "deny"},
            {"action": "provider.use", "resource": PROVIDER, "effect": "allow"},
        ],
        "permissions": [
            {"action": "*", "resource": "*", "effect": "allow"},
            *({"action": action, "resource": "*", "effect": "deny"} for action in DENIED_ACTIONS),
        ],
        "instructions": list(INSTRUCTIONS),
        "mcp": {}, "plugins": [], "lsp": False, "formatter": False,
        "snapshots": False, "share": "disabled", "update": "disable",
    }
