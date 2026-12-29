# Implementation notes

## Deviations

- 2026-11-25, #38 [10]: the plan assumed `kit doctor` exiting 0 with a red review line was a hole to close. It is the documented contract: the exit code covers rungs 0 to `--rung`, `--rung 3` already exits 1 on a red review, CI runs `--rung 2`, and `test_next_never_says_climb_a_gated_rung` pins exit 0 there. Changing it would turn CI red on `main` with no commit. Left the exit code alone and wrote the contract into the module docstring and `docs/ladder.md`.
- 2026-12-28, #38, PRs #48 to #50: the plan assumed that making three checks refuse what they cannot read ("rework to refuse") would end the cycle of review findings (12, then 5, then 12). The fourth review confirms every third-round case is fixed or red by contract, with no regression, and still reads NOT CLEAN on all three: the refusal is only as wide as the pattern that finds the places to refuse (`JS_SITE`, `CSS_SITE`, `graph_problems`, `top_level.txt`), and an adversarial input can step outside each. Stopped under the two-attempts rule instead of patching a fifth time; the findings are on the PRs and the next step is the owner's call.
