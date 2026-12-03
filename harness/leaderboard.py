"""harness/leaderboard.py — the r8 ranking in slide 65's format.

One row per (model, thinking level, time limit, mirror). The row shows the
group's first attempt (slide 65 ranks each model's first attempt); Pass@T and
TTFS are computed over all the group's attempts. Infra errors (ok=false) are
left out.

Only attempts run by slide 65's rules (the 8 h cap, no Nexus mirror) are
ranked. Any other cap (a short test run) or a mirror run goes in a second,
unranked table below, "Non-standard runs", whose rows show the cap in minutes
and the mirror flag: such a run never becomes, or changes, a ranked row.

- Rank: passed first, then share of the 9 checks, then hidden tests passed,
  then time, then cost.
- Result: `pass`, else `fail: perms` when permissions failed (and the
  service started, so the hidden tests ran), else `fail: <first failed check>`.
- Pass@T: the share of attempts that passed and finished within T (the
  attempt's finish time, not its snapshots). TTFS: the mean wall time of the
  passing attempts.
- Input: fresh input + cache reads + cache writes.
- Cost: opencode's own figure when above 0, else the estimate, else n/a.
- Model †: the attempt ran in a source-only sandbox (r8-sandbox v1.1.0+, no
  JVM): the agent could read the original Java code but not run it, as slide
  65's agents could. Such attempts get rows of their own, never merged with
  runnable-reference attempts of the same model.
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
STANDARD_TIME_LIMIT_S = 28800            # slide 65's cap
NONSTANDARD_TITLE = ("Non-standard runs (time limit or mirror differs from the slide-65 rules)")
NONSTANDARD_COLUMNS = ["Model", "Thinking", "Cap (min)", "Mirror", *COLUMNS[3:]]
SOURCE_ONLY = "source-only"
SOURCE_ONLY_MARK = " †"
SOURCE_ONLY_NOTE = ("† source-only sandbox: the agent could read the original Java code but "
                    "not run it (no JVM in r8-sandbox v1.1.0+). Slide 65's agents could run "
                    "it, so compare these rows with slide 65 with that in mind.")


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


def source_only(rec: dict) -> bool:
    return rec.get("java_reference") == SOURCE_ONLY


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
    time_limit_s: int = STANDARD_TIME_LIMIT_S
    mirror: bool = False
    sort_key: tuple = field(default=(), repr=False)

    def _stats(self) -> list[str]:
        return [self.result, self.checks_passed, self.hidden, self.time, self.ttfs,
                self.pass_1h, self.pass_2h, self.pass_4h, self.input, self.output, self.turns,
                self.cost]

    def cells(self, rank: int) -> list[str]:
        return [str(rank), self.model, self.thinking, *self._stats()]

    def nonstandard_cells(self) -> list[str]:
        return [self.model, self.thinking, f"{self.time_limit_s / 60:g}",
                "yes" if self.mirror else "no", *self._stats()]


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
        model=str(first.get("model_name") or first.get("model_slug") or "?")
        + (SOURCE_ONLY_MARK if source_only(first) else ""),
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
        time_limit_s=_time_limit(first), mirror=bool(first.get("mirror")),
        sort_key=(not passed, -share, -(hp if isinstance(hp, int) else -1), latency,
                  cost if cost is not None else float("inf")),
    )


def _time_limit(rec: dict) -> int:
    value = rec.get("time_limit_s")
    return int(value) if isinstance(value, (int, float)) else STANDARD_TIME_LIMIT_S


def is_standard(rec: dict) -> bool:
    """Run by slide 65's rules: the 8 h cap and no Nexus mirror."""
    return _time_limit(rec) == STANDARD_TIME_LIMIT_S and not rec.get("mirror")


def _groups(records: list[dict], standard: bool) -> list[Row]:
    groups: dict[tuple, list[dict]] = {}
    for rec in records:
        if not rec.get("ok") or rec.get("passed") is None:     # infra or never scored
            continue
        if is_standard(rec) != standard:
            continue
        name = str(rec.get("model_name") or rec.get("model_slug") or "?")
        key = (name, thinking(rec), _time_limit(rec), bool(rec.get("mirror")),
               source_only(rec))
        groups.setdefault(key, []).append(rec)
    return sorted((_row(g) for g in groups.values()), key=lambda r: r.sort_key)


def rows(records: list[dict]) -> list[Row]:
    """The ranked table: one row per (model_name, thinking), ok and scored
    records run by slide 65's rules only, in rank order."""
    return _groups(records, standard=True)


def nonstandard_rows(records: list[dict]) -> list[Row]:
    """One row per (model_name, thinking, time limit, mirror) for every other
    ok and scored record (a short test cap, a mirror run): never ranked."""
    return _groups(records, standard=False)


def footer(records: list[dict], table: list[Row]) -> str:
    per_row = ("one attempt per row" if all(r.attempts == 1 for r in table)
               else "first attempt per row; Pass@ and TTFS over all attempts")
    return f"{per_row} · {HIDDEN_SUITE} · {ROUTE}"


def _snapshot_lines(table: list[Row], nonstandard: bool = False) -> list[str]:
    out = []
    for r in table:
        extra = (f" · cap {r.time_limit_s / 60:g} min{' · mirror' if r.mirror else ''}"
                 if nonstandard else "")
        out.append(f"- {r.model} · {r.thinking}{extra}: {r.snapshots}")
    return out


def render(records: list[dict]) -> str:
    table, other = rows(records), nonstandard_rows(records)
    lines = ["# r8 leaderboard", ""]
    marked = any(r.model.endswith(SOURCE_ONLY_MARK) for r in table + other)
    if not table and not other:
        return "\n".join(lines + ["no scored attempts yet", ""])
    if table:
        lines += ["| " + " | ".join(COLUMNS) + " |", "|" + "---|" * len(COLUMNS)]
        lines += ["| " + " | ".join(r.cells(i)) + " |" for i, r in enumerate(table, 1)]
        lines += ["", footer(records, table), "",
                  "Snapshots (the first attempt's work scored at 1/2/4 h; not used for Pass@):", ""]
        lines += _snapshot_lines(table)
    else:
        lines += ["no standard (8 h, no mirror) attempts ranked yet"]
    if other:
        cols = NONSTANDARD_COLUMNS
        lines += ["", f"## {NONSTANDARD_TITLE}", "",
                  "Not ranked and not comparable with slide 65: the cap differs from 8 h "
                  "(a test run) or the agent used the Nexus mirror. Mirror: yes means "
                  "R8_CARGO_MIRROR or R8_MAVEN_MIRROR was set.", "",
                  "| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
        lines += ["| " + " | ".join(r.nonstandard_cells()) + " |" for r in other]
        lines += ["", footer(records, other), "", "Snapshots:", ""]
        lines += _snapshot_lines(other, nonstandard=True)
    if marked:
        lines += ["", SOURCE_ONLY_NOTE]
    return "\n".join(lines) + "\n"


def load_records(r8_home: Path) -> list[dict]:
    out = []
    for f in sorted((Path(r8_home) / "runs").rglob(RECORD_GLOB)):
        try:
            out.append(json.loads(f.read_text(encoding="utf-8")))
        except (OSError, json.JSONDecodeError):
            continue
    return out
