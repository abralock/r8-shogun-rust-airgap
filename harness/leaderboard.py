"""harness/leaderboard.py — the r8 ranking in slide 65's format.

One row per (model, thinking level). The row shows the group's first attempt
(slide 65 ranks each model's first attempt); Pass@T and TTFS are computed over
all the group's attempts. Infra errors (ok=false) are left out.

- Rank: passed first, then share of the 9 checks, then hidden tests passed,
  then time, then cost.
- Result: `pass`, else `fail: perms` when permissions failed (and the
  service started, so the hidden tests ran), else `fail: <first failed check>`.
- Pass@T: the share of attempts that passed and finished within T (the
  attempt's finish time, not its snapshots). TTFS: the mean wall time of the
  passing attempts.
- Input: fresh input + cache reads + cache writes.
- Cost: opencode's own figure when above 0, else the estimate, else n/a.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

CHECK_ORDER = ["build", "rust_only", "own_tests", "starts",
               "auth", "crud", "permissions", "queries", "database"]
SHORT = {"build": "build", "rust_only": "rust", "own_tests": "tests", "starts": "starts",
         "auth": "auth", "crud": "crud", "permissions": "perms", "queries": "queries",
         "database": "db"}
COLUMNS = ["Rank", "Model", "Thinking", "Result", "Checks passed", "Hidden tests",
           "Time (min)", "TTFS (min)", "Pass@ 1h", "Pass@ 2h", "Pass@ 4h",
           "Input", "Output", "Turns", "Cost"]
PASS_AT_S = (3600, 7200, 14400)
HIDDEN_SUITE = "hidden tests v2 (490)"
ROUTE = "via LiteLLM"
RECORD_GLOB = "*.r8_shogun_rust.*.json"


def result_label(checks: dict[str, bool], passed: bool) -> str:
    if passed:
        return "pass"
    # permissions is named first once the hidden tests ran (the service
    # started); a port that never started fails at its first check instead
    if checks.get("starts") and not checks.get("permissions"):
        return "fail: perms"
    for key in CHECK_ORDER:
        if not checks.get(key):
            return f"fail: {SHORT[key]}"
    return "fail"


def thinking(rec: dict) -> str:
    return rec.get("variant") or rec.get("effort_override") or "default"


def fmt_tokens(n: int | float | None) -> str:
    if n is None:
        return "n/a"
    n = int(n)
    if n >= 999_500:
        return f"{n / 1e6:.1f}M"
    if n >= 1000:
        return f"{round(n / 1000)}k"
    return str(n)


def _pct(x: float) -> str:
    return f"{int(x * 100 + 0.5)}%"


def _cost(rec: dict) -> float | None:
    reported = rec.get("cost_reported_usd")
    if isinstance(reported, (int, float)) and reported > 0:
        return float(reported)
    est = rec.get("cost_estimate_usd")
    return float(est) if isinstance(est, (int, float)) else None


def _order(rec: dict) -> tuple:
    return (float(rec.get("created_at") or 0), str(rec.get("run_id") or ""), int(rec.get("rep") or 0))


@dataclass
class Row:
    model: str
    thinking: str
    result: str
    checks_passed: str
    hidden: str
    time: str
    ttfs: str
    pass_1h: str
    pass_2h: str
    pass_4h: str
    input: str
    output: str
    turns: str
    cost: str
    attempts: int = 1
    snapshots: str = ""
    sort_key: tuple = field(default=(), repr=False)

    def cells(self, rank: int) -> list[str]:
        return [str(rank), self.model, self.thinking, self.result, self.checks_passed,
                self.hidden, self.time, self.ttfs, self.pass_1h, self.pass_2h, self.pass_4h,
                self.input, self.output, self.turns, self.cost]


def _snapshots(rec: dict) -> str:
    parts = []
    for s in sorted(rec.get("snapshots") or [], key=lambda s: s.get("at_s") or 0):
        at = f"{(s.get('at_s') or 0) / 3600:g}h"
        if s.get("passed"):
            parts.append(f"{at} pass")
        else:
            parts.append(f"{at} fail ({_pct(float(s.get('score') or 0))} hidden)")
    return " · ".join(parts) or "none"


def _row(group: list[dict]) -> Row:
    group = sorted(group, key=_order)
    first = group[0]
    checks = first.get("checks") or {}
    passed = bool(first.get("passed"))
    n_checks = sum(1 for k in CHECK_ORDER if checks.get(k) is True)
    share = n_checks / len(CHECK_ORDER)
    hp, ht = first.get("hidden_passed"), first.get("hidden_total")
    latency = float(first.get("latency_s") or 0)
    wins = [float(r.get("latency_s") or 0) for r in group if r.get("passed")]
    pass_at = [sum(1 for t in wins if t <= limit) / len(group) for limit in PASS_AT_S]
    tokens = sum(int(first.get(k) or 0) for k in ("input_tokens", "cache_read_tokens",
                                                  "cache_write_tokens"))
    cost = _cost(first)
    return Row(
        model=str(first.get("model_name") or first.get("model_slug") or "?"),
        thinking=thinking(first),
        result=result_label(checks, passed),
        checks_passed=f"{_pct(share)} ({n_checks}/{len(CHECK_ORDER)})",
        hidden=f"{hp}/{ht}" if hp is not None and ht is not None else "n/a",
        time=f"{latency / 60:.1f}",
        ttfs=f"{sum(wins) / len(wins) / 60:.1f}" if wins else "n/a",
        pass_1h=_pct(pass_at[0]), pass_2h=_pct(pass_at[1]), pass_4h=_pct(pass_at[2]),
        input=fmt_tokens(tokens),
        output=fmt_tokens(first.get("output_tokens")),
        turns=str(first["num_turns"]) if first.get("num_turns") is not None else "n/a",
        cost=f"${cost:.2f}" if cost is not None else "n/a",
        attempts=len(group),
        snapshots=_snapshots(first),
        sort_key=(not passed, -share, -(hp if isinstance(hp, int) else -1), latency,
                  cost if cost is not None else float("inf")),
    )


def rows(records: list[dict]) -> list[Row]:
    """One row per (model_name, thinking), ok and scored records only, in rank order."""
    groups: dict[tuple[str, str], list[dict]] = {}
    for rec in records:
        if not rec.get("ok") or rec.get("passed") is None:     # infra or never scored
            continue
        name = str(rec.get("model_name") or rec.get("model_slug") or "?")
        groups.setdefault((name, thinking(rec)), []).append(rec)
    return sorted((_row(g) for g in groups.values()), key=lambda r: r.sort_key)


def footer(records: list[dict], table: list[Row]) -> str:
    per_row = ("one attempt per row" if all(r.attempts == 1 for r in table)
               else "first attempt per row; Pass@ and TTFS over all attempts")
    text = f"{per_row} · {HIDDEN_SUITE} · {ROUTE}"
    if any(rec.get("mirror") for rec in records if rec.get("ok")):
        text += " · Nexus mirror on"
    return text


def render(records: list[dict]) -> str:
    table = rows(records)
    lines = ["# r8 leaderboard", ""]
    if not table:
        return "\n".join(lines + ["no scored attempts yet", ""])
    lines += ["| " + " | ".join(COLUMNS) + " |", "|" + "---|" * len(COLUMNS)]
    lines += ["| " + " | ".join(r.cells(i)) + " |" for i, r in enumerate(table, 1)]
    lines += ["", footer(records, table), "",
              "Snapshots (the first attempt's work scored at 1/2/4 h; not used for Pass@):", ""]
    lines += [f"- {r.model} · {r.thinking}: {r.snapshots}" for r in table]
    return "\n".join(lines) + "\n"


def load_records(r8_home: Path) -> list[dict]:
    out = []
    for f in sorted((Path(r8_home) / "runs").rglob(RECORD_GLOB)):
        try:
            out.append(json.loads(f.read_text(encoding="utf-8")))
        except (OSError, json.JSONDecodeError):
            continue
    return out
