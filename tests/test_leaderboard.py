import copy
import json
from pathlib import Path

import pytest

from harness import leaderboard as lb

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "records"

# Slide 65 (r8-ranked), verbatim: one attempt per row, hidden tests v2 = 490.
SLIDE_65 = """\
| Rank | Model | Thinking | Result | Checks passed | Hidden tests | Time (min) | TTFS (min) | Pass@ 1h | Pass@ 2h | Pass@ 4h | Input | Output | Turns | Cost |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | Opus 5.5 | high | pass | 100% (9/9) | 490/490 | 154.0 | 154.0 | 0% | 0% | 100% | 64.5M | 322k | 192 | $26.29 |
| 2 | Sonnet 5.5 | high | fail: crud | 78% (7/9) | 483/490 | 63.4 | n/a | 0% | 0% | 0% | 23.3M | 218k | 105 | $6.19 |
| 3 | Qwen3.8 Max · oc | high | fail: crud | 78% (7/9) | 478/490 | 186.5 | n/a | 0% | 0% | 0% | 73.0M | 363k | 226 | $21.60 |
| 4 | Haiku 5.5 | medium | fail: perms | 67% (6/9) | 477/490 | 63.3 | n/a | 0% | 0% | 0% | 39.4M | 355k | 126 | $3.37 |
| 5 | Haiku 5.5 | high | fail: perms | 67% (6/9) | 468/490 | 57.6 | n/a | 0% | 0% | 0% | 53.0M | 385k | 148 | $4.18 |
| 6 | GLM-5.3 · oc | high | fail: perms | 56% (5/9) | 463/490 | 163.4 | n/a | 0% | 0% | 0% | 110.2M | 384k | 344 | $31.57 |
"""


def _cells(line):
    return [c.strip() for c in line.strip().strip("|").split("|")]


SLIDE_ROWS = [_cells(ln) for ln in SLIDE_65.splitlines()[2:]]


def records():
    return [json.loads(f.read_text(encoding="utf-8")) for f in sorted(FIXTURES.glob("*.json"))]


def table_rows(md):
    lines = [ln for ln in md.splitlines() if ln.startswith("| ")]
    return [_cells(ln) for ln in lines[1:]]


def by_name(rows, name, thinking="high"):
    [r] = [r for r in rows if r.model == name and r.thinking == thinking]
    return r


def test_six_fixtures():
    assert len(records()) == 6
    for r in records():
        assert r["output_text"] == r["final_message"] == r["goal"] == ""


def test_result_labels():
    rows = lb.rows(records())
    assert by_name(rows, "Opus 5.5").result == "pass"
    assert by_name(rows, "Sonnet 5.5").result == "fail: crud"
    assert by_name(rows, "Haiku 5.5", "medium").result == "fail: perms"
    assert by_name(rows, "GLM-5.3 · oc").result == "fail: perms"
    checks = dict.fromkeys(lb.CHECK_ORDER, True)
    assert lb.result_label(checks, True) == "pass"
    for key, short in [("build", "build"), ("rust_only", "rust"), ("own_tests", "tests"),
                       ("starts", "starts"), ("auth", "auth"), ("crud", "crud"),
                       ("permissions", "perms"), ("queries", "queries"), ("database", "db")]:
        assert lb.result_label({**checks, key: False}, False) == f"fail: {short}"
    # permissions is named even when an earlier check failed too
    assert lb.result_label({**checks, "auth": False, "permissions": False}, False) == "fail: perms"
    # nothing started, so the hidden tests never ran: the first failed check is named
    assert lb.result_label(dict.fromkeys(lb.CHECK_ORDER, False), False) == "fail: build"


def test_opus_row():
    r = by_name(lb.rows(records()), "Opus 5.5")
    assert r.checks_passed == "100% (9/9)" and r.hidden == "490/490"
    assert (r.time, r.ttfs) == ("154.0", "154.0")
    assert (r.pass_1h, r.pass_2h, r.pass_4h) == ("0%", "0%", "100%")
    assert (r.input, r.output, r.turns, r.cost) == ("64.5M", "322k", "192", "$26.29")


def test_sonnet_row():
    r = by_name(lb.rows(records()), "Sonnet 5.5")
    assert r.checks_passed == "78% (7/9)" and r.hidden == "483/490"
    assert (r.time, r.ttfs) == ("63.4", "n/a")
    assert (r.pass_1h, r.pass_2h, r.pass_4h) == ("0%", "0%", "0%")


def test_rank_order():
    assert [(r.model, r.thinking) for r in lb.rows(records())] == [
        ("Opus 5.5", "high"), ("Sonnet 5.5", "high"), ("Qwen3.8 Max · oc", "high"),
        ("Haiku 5.5", "medium"), ("Haiku 5.5", "high"), ("GLM-5.3 · oc", "high")]


def test_render_matches_slide_65_column_by_column():
    md = lb.render(records())
    got = table_rows(md)
    header = [ln for ln in md.splitlines() if ln.startswith("| ")][0]
    assert _cells(header) == lb.COLUMNS == _cells(SLIDE_65.splitlines()[0])
    assert len(got) == len(SLIDE_ROWS) == 6
    for want_row, got_row in zip(SLIDE_ROWS, got):
        for col, want, have in zip(lb.COLUMNS, want_row, got_row):
            assert have == want, f"{want_row[1]} {want_row[2]}: {col}: {have!r} != {want!r}"
    assert SLIDE_65 in md
    assert "one attempt per row · hidden tests v2 (490) · via LiteLLM" in md
    assert "Nexus mirror on" not in md


def test_infra_records_excluded():
    recs = records()
    infra = copy.deepcopy(recs[0])
    infra.update(model_name="Infra Model", ok=False, error="infra: opencode error: provider.auth")
    md = lb.render(recs + [infra])
    assert "Infra Model" not in md
    assert table_rows(md) == SLIDE_ROWS


def test_thinking_reads_variant_then_effort_then_default():
    rec = records()[0]
    assert lb.thinking({**rec, "variant": "low"}) == "low"
    assert lb.thinking({**rec, "variant": None}) == "high"            # effort_override
    assert lb.thinking({**rec, "variant": None, "effort_override": None}) == "default"


def test_cost_reported_wins_when_positive():
    rec = {**opus(), "cost_reported_usd": 1.234}
    assert lb.rows([rec])[0].cost == "$1.23"
    rec = {**rec, "cost_reported_usd": 0.0, "cost_estimate_usd": None}
    assert lb.rows([rec])[0].cost == "n/a"


def opus():
    return json.loads((FIXTURES / "claude-opus-5-5.r8_shogun_rust.20261120T140449Z.json").read_text())


def test_several_attempts_share_a_row():
    first = opus()
    second = {**first, "run_id": "20261201T000000Z", "created_at": first["created_at"] + 1,
              "passed": False, "latency_s": 600.0}
    md = lb.render([second, first])
    [row] = table_rows(md)
    # the row shows the first attempt; Pass@ and TTFS cover both
    assert row[3] == "pass" and row[6] == "154.0" and row[7] == "154.0"
    assert row[8:11] == ["0%", "0%", "50%"]
    assert "one attempt per row" not in md


# ---------------------------------- final review I2: non-standard runs apart ---
def main_table(md):
    return table_rows(md.split(lb.NONSTANDARD_TITLE)[0])


def second_table(md):
    assert lb.NONSTANDARD_TITLE in md
    return table_rows(md.split(lb.NONSTANDARD_TITLE)[1])


def test_short_cap_run_is_not_ranked_and_listed_apart():
    first = opus()
    # an earlier, short test run of the same model and thinking that "passed"
    smoke = {**first, "run_id": "20261101T000000Z", "created_at": first["created_at"] - 86400,
             "time_limit_s": 1200, "passed": False, "latency_s": 1200.0,
             "checks": {**first["checks"], "crud": False}, "hidden_passed": 100}
    recs = records() + [smoke]
    assert [r.cells(i) for i, r in enumerate(lb.rows(recs), 1)] == \
        [r.cells(i) for i, r in enumerate(lb.rows(records()), 1)]
    md = lb.render(recs)
    assert SLIDE_65 in md and main_table(md) == SLIDE_ROWS
    [row] = second_table(md)
    assert row[:5] == ["Opus 5.5", "high", "20", "no", "fail: crud"]
    assert row[6] == "100/490"
    assert "one attempt per row · hidden tests v2 (490) · via LiteLLM" in md


def test_mirror_run_is_not_ranked_and_listed_apart():
    first = opus()
    mirror = {**first, "run_id": "20261201T000000Z", "created_at": first["created_at"] + 1,
              "passed": False, "latency_s": 600.0, "mirror": True}
    md = lb.render(records() + [mirror])
    assert SLIDE_65 in md and main_table(md) == SLIDE_ROWS
    [row] = second_table(md)
    assert row[:5] == ["Opus 5.5", "high", "480", "yes", "fail"]
    # the ranked table's footer never claims the mirror (M6)
    ranked_part = md.split(lb.NONSTANDARD_TITLE)[0]
    assert "mirror" not in ranked_part.lower()
    assert lb.nonstandard_rows(records() + [mirror])[0].attempts == 1


def test_only_nonstandard_runs():
    rec = {**opus(), "time_limit_s": 600}
    md = lb.render([rec])
    assert main_table(md) == []
    assert "no standard (8 h, no mirror) attempts ranked yet" in md
    [row] = second_table(md)
    assert row[2:4] == ["10", "no"]


def test_old_records_without_a_time_limit_count_as_standard():
    rec = opus()
    del rec["time_limit_s"]
    rec.pop("mirror", None)
    assert len(lb.rows([rec])) == 1 and lb.nonstandard_rows([rec]) == []


def test_token_and_time_formats():
    assert lb.fmt_tokens(999) == "999"
    assert lb.fmt_tokens(322_366) == "322k"
    assert lb.fmt_tokens(999_600) == "1.0M"
    assert lb.fmt_tokens(64_478_186) == "64.5M"


def test_no_records():
    assert "no scored attempts yet" in lb.render([])


@pytest.mark.parametrize("passed_hidden", [None])
def test_missing_hidden_counts_show_na(passed_hidden):
    rec = {**records()[0], "hidden_passed": passed_hidden}
    assert lb.rows([rec])[0].hidden == "n/a"


def test_unscored_records_are_not_ranked():
    rec = {**opus(), "ok": True, "passed": None, "checks": {}}
    assert lb.rows([rec]) == []
    assert "no scored attempts yet" in lb.render([rec])


def test_source_only_rows_are_marked_and_kept_apart():
    recs = records()
    opus = copy.deepcopy(next(r for r in recs if r["model_name"] == "Opus 5.5"))
    opus["java_reference"] = "source-only"
    opus["run_id"] += "-so"
    md = lb.render(recs + [opus])
    rows = table_rows(md)
    names = [r[1] for r in rows]
    assert "Opus 5.5" in names and "Opus 5.5 †" in names      # never merged
    assert lb.SOURCE_ONLY_NOTE in md
    # without source-only records the slide-65 table is unchanged and has no note
    assert lb.SOURCE_ONLY_NOTE not in lb.render(recs)
