# Ten-Case Campaign 001

NL2Context: all ten calls blocked by context-window overflow; flat/HKB accuracy is unavailable.
NL2SQL: isolated, reference-selected metadata; five of ten cases passed evidence/action checks.

| Case | Expected action | NL2SQL |
|---|---|---|
| exact-methane | answer | PASS |
| exact-index | answer | PASS |
| multi-country | answer | PASS |
| multi-year | answer | PASS |
| multi-context | answer | FAIL |
| ambiguous-emissions | clarify | FAIL |
| ambiguous-index | clarify | FAIL |
| missing-year | missing_observation | PASS |
| unavailable-unit | unresolved_series | FAIL |
| unavailable-measure | incomplete | FAIL |

The campaign consumed exactly 20 transport attempts. No new embeddings or retries of the campaign were executed. Raw errors and original scores remain preserved.

A prepared, unexecuted follow-up uses `--project-entities --context-only`, with ten requests. Projection uses only exact entity names from the question and the metadata catalog; no reference identities or answers are used.
