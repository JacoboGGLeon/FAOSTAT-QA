# Offline Diagnosis of Tool-First Live Campaign 002

No new inference, embeddings, retries, score replacement, or model changes were made. analysis.json binds each diagnosis to the original RunResult SHA-256. Flags overlap; counts are not exclusive causal attribution. Requested years are extracted from these ten English questions after removing the explicitly stated index base (2014-2016 = 100); this is a diagnostic reference, not a production parser.

## Retrieval

All required series (or all reference alternatives for clarification) were present in the saved pre-pack Tool results in all twenty runs. No required-series recall failure is observed at this boundary. This does not certify ranking generally: BM25 mixes unrelated measures and lacks coverage-aware ordering. One multi-country flat result reached the eight-candidate cap, but retained the required series. Exact-name entity scope and lexical L3 routing remain limited. No dense retrieval was evaluated.

## Truncation and composition

The initial pack retained every returned candidate in all twenty runs. The subsequent actual-message budgeting pass, which includes SDK Context/lineage, reduced flat to two/three rows and HKB to one. It removed required series/alternatives in nine runs: both methods for multi-country, multi-context, ambiguous-emissions and unavailable-measure, plus HKB ambiguous-index. These failures cannot fairly be assigned solely to the model. Same byte cap does not imply same candidate information: HKB pays more lineage overhead. Every packet has truncated=true, but that flag alone does not prove a required candidate was lost.

## Model and contract

Nineteen of twenty decisions disagree with the requested year list. Seven select decisions with empty years are later classified as answer. Even with every required candidate available, five runs have wrong action/selection/alternatives: flat ambiguous-index; both missing-year; both unavailable-unit. Multiple countries/measures are additionally confounded by packing losses. Four non-clarify decisions carry ambiguity_ids; the schema validates types/aliases but lacks cross-field semantic rules. The sole original full pass (flat exact-index) also carries unused ambiguity_ids, so 1/10 is an original-score result, not strict semantic acceptance. No counterfactual model success is inferred from candidate availability.

## Evaluation

The evaluator computes missing observations only inside selected-series x years. Empty years leave missing=false and map select to answer: a vacuous action classification. Row equality still rejects the seven empty-year selections, so this does not explain away the poor full score. The evaluator lacks explicit year equality and action-dependent field consistency. Empty expected rows can trivially match for ambiguity/unavailable cases; action and identity checks are essential. Comparing deterministic reference row IDs is a downstream lookup proxy, not generated SQL quality. Original 1/10 flat and 0/10 HKB remain untouched; no corrected accuracy is claimed.

## Changes required before another live campaign

Budget/project semantic Context without sacrificing the candidate payload to irrelevant lineage; retain full traces outside actor input. Add coverage-aware packing and report required-candidate recall at retrieval and final-payload boundaries independently. Treat dropped candidates as incomplete coverage rather than absence. Validate requested years, mutually consistent action/selected/ambiguity fields, and nonempty years before observation lookup. Report retrieval recall, packing retention, year extraction, decision correctness and downstream lookup separately. Add offline regression controls for empty years, contradictory fields, multiple-country/measure coverage and index-base dates before changing the frozen composition. Record any fix as a new profile; do not rerun or overwrite this campaign implicitly.
