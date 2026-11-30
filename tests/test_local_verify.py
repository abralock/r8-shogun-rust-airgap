"""tools/local_verify.sh smoke writes a LiteLLM config that caps upstream spend."""
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "tools" / "local_verify.sh"


def dry_smoke(tmp_path, **env):
    full = {"PATH": os.environ["PATH"], "HOME": str(tmp_path), "R8_HOME": str(tmp_path / "home"),
            "PYTHON": sys.executable, "R8_SMOKE_DRY": "1", "R8_SMOKE_UPSTREAM": "mock", **env}
    return subprocess.run(["bash", str(SCRIPT), "smoke"], env=full, capture_output=True,
                          text=True, timeout=60)


def test_smoke_config_has_a_5_dollar_deployment_budget_with_prices(tmp_path):
    p = dry_smoke(tmp_path)
    assert p.returncode == 0, p.stderr
    cfg = p.stdout
    assert "      max_budget: 5.0\n" in cfg
    assert "      budget_duration: 1d\n" in cfg
    # explicit prices, so LiteLLM's response_cost (what the budget counts) is never 0
    assert "      input_cost_per_token: 1.5e-07\n" in cfg
    assert "      output_cost_per_token: 4.6999999999999995e-07\n" in cfg
    assert "      cache_read_input_token_cost: 1.6e-08\n" in cfg
    assert "master_key: os.environ/LITELLM_MASTER_KEY" in cfg
    assert "sk-" not in cfg
    assert not (tmp_path / "home" / "opencode.json").exists()


def test_smoke_refuses_a_budget_above_5(tmp_path):
    p = dry_smoke(tmp_path, R8_SMOKE_BUDGET="6")
    assert p.returncode != 0
    assert "R8_SMOKE_BUDGET must be > 0 and at most 5" in p.stderr
