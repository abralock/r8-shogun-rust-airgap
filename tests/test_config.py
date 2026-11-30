import json
from pathlib import Path

import pytest

from harness import config
from harness.config import ConfigError

ROOT = Path(__file__).resolve().parent.parent
EXAMPLE = ROOT / "config" / "opencode.json"


def tpl():
    return config.load_template(Path("/nonexistent-r8-home"))


def legacy_tpl():
    return {"provider": {"litellm": {
        "npm": "@ai-sdk/openai-compatible", "name": "LiteLLM",
        "options": {"baseURL": "http://litellm.corp:4000/v1", "apiKey": "{env:LITELLM_API_KEY}"},
        "models": {"m1": {"name": "M one", "limit": {"context": 1000, "output": 100},
                          "cost": {"input": 3, "output": 15, "cache_read": 0.3, "cache_write": 3.75},
                          "variants": {"high": {"reasoning_effort": "high"}}}}}}}


def test_example_template_is_the_baked_fallback():
    t = tpl()
    assert t[config.SOURCE_KEY] == str(EXAMPLE)
    models = config.models(t)
    assert list(models) == ["claude-fable-5-2", "claude-opus-5-5", "claude-sonnet-5-5",
                            "claude-haiku-5-5", "gpt-6-sol", "gpt-6-terra", "gpt-6-luna",
                            "gemini-REPLACE_ME"]
    for m in models.values():
        assert m["name"] and m["limit"]["context"] and m["limit"]["output"]
        assert config.variant_ids(m) == ["high", "medium", "low"]
        assert [v["body"] for v in m["variants"]] == [{"reasoning_effort": e}
                                                      for e in ("high", "medium", "low")]


def test_render_only_litellm_and_denies_others():
    t = tpl()
    t["providers"]["other"] = {"name": "x"}
    cfg = config.render_attempt_config(t, "claude-opus-5-5", "high")
    assert list(cfg["providers"]) == ["litellm"]
    assert list(cfg["providers"]["litellm"]["models"]) == ["claude-opus-5-5"]
    assert cfg["policies"] == [{"action": "provider.use", "resource": "*", "effect": "deny"},
                               {"action": "provider.use", "resource": "litellm", "effect": "allow"}]
    assert cfg["permissions"] == [
        {"action": "*", "resource": "*", "effect": "allow"},
        {"action": "subagent", "resource": "*", "effect": "deny"},
        {"action": "webfetch", "resource": "*", "effect": "deny"},
        {"action": "websearch", "resource": "*", "effect": "deny"}]
    model = {"providerID": "litellm", "model": "claude-opus-5-5"}
    assert cfg["model"] == model and cfg["agents"] == {"title": {"model": model}}
    assert cfg["instructions"] == ["/gate1/system.md", "/work/AGENTS.md"]
    assert (cfg["mcp"], cfg["plugins"], cfg["lsp"], cfg["formatter"], cfg["snapshots"],
            cfg["share"], cfg["update"]) == ({}, [], False, False, False, "disabled", "disable")
    assert config.SOURCE_KEY not in json.dumps(cfg)


def test_variant_body():
    """opencode 2.2.5 drops agents.build.request.body for this provider (Task 5):
    the variant stays on the model and is selected with --model litellm/<id>#<v>."""
    cfg = config.render_attempt_config(tpl(), "claude-opus-5-5", "high")
    assert "build" not in cfg["agents"]
    variants = cfg["providers"]["litellm"]["models"]["claude-opus-5-5"]["variants"]
    assert {"id": "high", "body": {"reasoning_effort": "high"}} in variants
    assert config.model_ref("claude-opus-5-5", "high") == "litellm/claude-opus-5-5#high"
    assert config.model_ref("claude-opus-5-5", None) == "litellm/claude-opus-5-5"


def test_unknown_model_rejected():
    with pytest.raises(ConfigError) as e:
        config.validate(tpl(), "nope", None)
    msg = str(e.value)
    assert "model 'nope' is not in" in msg and str(EXAMPLE) in msg and "claude-opus-5-5" in msg


def test_unknown_variant_rejected():
    with pytest.raises(ConfigError) as e:
        config.validate(tpl(), "claude-opus-5-5", "ultra")
    assert str(e.value) == ("variant 'ultra' is not defined for model 'claude-opus-5-5' "
                            "(have: high, medium, low)")


def test_model_without_variants_runs_default():
    t = tpl()
    t["providers"]["litellm"]["models"]["internal-coder"] = {
        "name": "Internal Coder", "limit": {"context": 128000, "output": 16000}}
    config.validate(t, "internal-coder", None)                       # accepted
    cfg = config.render_attempt_config(t, "internal-coder", None)
    assert "variants" not in cfg["providers"]["litellm"]["models"]["internal-coder"]
    assert config.model_ref("internal-coder", None) == "litellm/internal-coder"
    with pytest.raises(ConfigError) as e:
        config.validate(t, "internal-coder", "X")
    assert str(e.value) == "variant 'X' is not defined for model 'internal-coder' (have: none)"


def test_legacy_shape_rendered_in_native_shape():
    t = legacy_tpl()
    config.validate(t, "m1", "high")
    cfg = config.render_attempt_config(t, "m1", "high")
    p = cfg["providers"]["litellm"]
    assert "provider" not in cfg
    assert p["package"] == "aisdk:@ai-sdk/openai-compatible"
    assert p["settings"] == {"baseURL": "http://litellm.corp:4000/v1",
                             "apiKey": "{env:LITELLM_API_KEY}"}
    m = p["models"]["m1"]
    assert m["variants"] == [{"id": "high", "body": {"reasoning_effort": "high"}}]
    assert m["cost"] == [{"input": 3, "output": 15, "cache": {"read": 0.3, "write": 3.75}}]
    assert config.cost_rates(t, "m1") == {"input": 3, "output": 15, "cache_read": 0.3,
                                          "cache_write": 3.75}
    assert config.env_refs(t) == ["LITELLM_API_KEY"]


def test_litellm_host():
    assert config.litellm_host(tpl()) == "litellm.example.internal"
    assert config.litellm_host(legacy_tpl()) == "litellm.corp"


def test_secrets_literal_and_env(monkeypatch):
    monkeypatch.setenv("LITELLM_API_KEY", "env-key-0123456789")
    assert set(config.secrets(tpl())) == {"sk-REPLACE_ME", "env-key-0123456789"}
    leg = config.secrets(legacy_tpl())
    assert "{env:LITELLM_API_KEY}" not in leg and leg == ["env-key-0123456789"]
    monkeypatch.delenv("LITELLM_API_KEY")
    assert config.secrets(legacy_tpl()) == []


def test_r8_home_template_preferred(tmp_path):
    t = json.loads(EXAMPLE.read_text())
    t["providers"]["litellm"]["models"] = {"only-here": {"name": "Only here"}}
    (tmp_path / "opencode.json").write_text(json.dumps(t))
    got = config.load_template(tmp_path)
    assert list(config.models(got)) == ["only-here"]
    assert got[config.SOURCE_KEY] == str(tmp_path / "opencode.json")


def test_broken_template_names_its_path(tmp_path):
    (tmp_path / "opencode.json").write_text("{not json")
    with pytest.raises(ConfigError, match=str(tmp_path / "opencode.json") + ": "):
        config.load_template(tmp_path)
    (tmp_path / "opencode.json").write_text(json.dumps({"providers": {"openai": {}}}))
    with pytest.raises(ConfigError, match="no provider 'litellm'"):
        config.load_template(tmp_path)


def test_placeholders_reported():
    assert config.placeholder_problems(tpl())
    t = legacy_tpl()
    assert config.placeholder_problems(t) == []
