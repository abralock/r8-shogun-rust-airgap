# Leaderboard fixtures (pinned to slide 65)

The six r8 run records behind slide 65's ranked rows (each model's first
attempt), copied from the original harness and reduced to metadata and
numbers: `output_text`, `final_message` and `goal` are empty (no port is
shipped), snapshots keep only `at_s/passed/score/checks/reason`, and the
`rescored` history is dropped.

The values are pinned to slide 65, not to the original records' history:

- `model_name` is the slide's display name (`Opus 5.5`, `Qwen3.8 Max · oc`, ...);
- `hidden_passed` / `hidden_total` are the slide's hidden-test counts on the
  490-scenario suite (Opus and Haiku high were rescored on 490 from saved code);
- Qwen's `cost_reported_usd` is removed, so its cost is the list-price
  estimate the slide shows ($21.60).

`tests/test_leaderboard.py` checks that `harness.leaderboard.render` prints
slide 65's table exactly from these records.
