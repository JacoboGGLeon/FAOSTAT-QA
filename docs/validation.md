# Validation scope

Target SDK: agentic-systems==2.1.9. Reviewed wheel SHA-256:
`c0e8f7046dd4a839225f2673de8d5cceecef7d8ba7cecbc00bd706fa5311c233`.
The matching authoring skill is installed in `.agents/skills/agentic-systems`.

30 local tests passed on Python 3.14, including an installed-wheel run. Wheel and
sdist passed twine check.

Local tests cover the synthetic positive comparison, equal SQL/evidence, omitted
identity, absent year, source ambiguity, retained conflicts, SQLite read-only
execution, snapshot mismatch, offline actor declaration and persistent embedding
attempt budgets. The embedding transport test is a deterministic stub.

The already audited real rice snapshot was imported into SQLite: 891 series and
49,566 observations, across GT and QI. Import does not establish independent
benchmark ground truth or equivalence to Zenodo. GT supplies emissions; QI supplies
production indices, not rice production volume or value. The broader rice case
must remain pending until its required tables and independent reference exist.

Native Ollama embedding and schema-constrained extraction smoke tests passed;
see evidence/local-smoke-001. The calls ran inside Agentic Systems Tools.

The SDK ollama-runtime/native actor was tested: structured output passed; the
required Tool executed, but finalization failed with max_turns_exceeded under
a one-turn configuration. The corrected profile passed both stages in a new three-request campaign;
see evidence/ollama-adapter-002. SQLite-vec
0.1.9 exact similarity and filtered lookup passed using existing embeddings.

Not run: broad/repeated actor acceptance, embedding ranking in retrievers, language-generated QuerySpec/SQL,
Athena/ADA integration and the full original corpus. The first experiment uses
frozen QuerySpecs. Returning observed rows is the initial answer contract;
aggregation, country eligibility and derived calculations need explicit case rules.


Ground-truth preparation: all 49,566 GT/QI rice records were read directly from
source CSVs into a method-independent database. Ten reference cases were frozen
in benchmarks/rice-v1. Hashes and reference SQL passed verification; eight unique
supporting records were reread from original CSVs. No additional model evaluation
was run. The initial context-label draft was corrected before the final freeze;
local draft directories remain preserved. External human adjudication and an
independent FAOSTAT edition comparison remain pending.


The first real ten-case campaign ran with exactly 20 transport attempts. All
NL2Context calls were rejected for context-window overflow before retrieval;
flat/HKB accuracy is therefore unavailable. Isolated SQL passed 5/10 cases.
Original failures and a separate diagnostic analysis are preserved under
evidence/golden-campaign-001. No corrected campaign has been executed.


Tool-first composition checks: 20 offline graph runs on the ten questions passed
with deterministic fixture decisions, plus mocked-transport SDK serialization
checks. Maximum computed input size was 3,296 bytes. These checks are infrastructure
acceptance only; no new live model results or retrieval accuracy were measured.
The notebook was read statically as design input and was not executed or copied.


Tool-first live campaign 002: 20/20 schema-valid decisions without context overflow; full acceptance flat 1/10, HKB 0/10. All packets truncated; see ADR and evidence/tool-first-live-002. No generated NL2SQL was run.


Tool-first v2: 37 offline tests passed. All twenty real-catalog fixture runs retained every retrieved and required candidate, maximum 3,237 message bytes. Evidence: tool-first-v2-offline-003. No new live inference; ADR records temporal-profile limits and semantic rejection rules.


Corrected live v2 campaign: 20 attempts, flat 2/10 and HKB 1/10 full acceptance. Every required identity retained in 20/20 packets. Fourteen year-validation failures and one inconsistent select decision; five semantically valid decisions. Comparison is descriptive across changed profiles. Evidence: tool-first-v2-live-001; see ADR.


V3 temporal ownership: 45 offline tests and twenty real-catalog fixture traversals passed, maximum 3,020 message bytes. Years are Tool-produced, not model-extracted. No new inference. Evidence: temporal-owner-offline-001.


V3 live campaign: twenty attempts, flat 3/10 and HKB 4/10. Tool years matched 20/20; fifteen selections semantically valid; all required identities retained. Temporal ownership differs from V2; comparison is descriptive. Evidence: tool-first-v3-live-001.


V4 metadata obligations: 60 offline tests and twenty final real-catalog fixture reference checks passed. Maximum calculated input 2,824 bytes. Intermediate 16/20 fixture run retained. Evidence: coverage-offline-001/002; no live inference. See ADR for scope and changed experimental interpretation.


V4 live campaign: twenty attempts, flat 5/10 and HKB 6/10. Eleven decisions accepted and reference-correct; nine rejected. Tool years and required identities preserved in 20/20. Maximum calculated input 2,824 bytes. Comparison with V3 is descriptive across changed policies. Evidence: tool-first-v4-live-001; no generated NL2SQL.


V5 per-query contract: 65 offline tests passed; twenty fixture traversals preserved validated business decisions, maximum calculated 2,841 bytes. Nine historical rejected responses excluded; eleven historical passes still admissible. SDK native output_schema is prompt plus post-validation, not provider constrained decoding. No new inference. See ADR and v4-rejection-diagnosis-offline-002.


V5 live campaign: twenty attempts without retries; flat 10/10 and HKB 10/10, all packet contracts and independent reference checks passed. Tool years and required identities retained 20/20; maximum calculated input 2,841 bytes. Requests still omit response_format. These are development-set policy-compliance results, not unconstrained model accuracy or general retriever superiority. Evidence: tool-first-v5-live-001. No generated NL2SQL.


Recovered-context NL2SQL live campaign: twenty common-generator calls over archived V5 contexts, no new retrieval. Flat 7/10 and HKB 7/10; all twenty SQLDraft outputs valid, six scope rejections before execution, eight successful reads and six correct abstentions. All ten projected input pairs and draft pairs were identical. Maximum actual messages 2,337 bytes. Evidence: recovered-sql-live-001. Implementation passed 73 offline installed-wheel tests before inference.


Recovered SQL V2 symbolic binding: 81 offline tests passed; twenty real-context deterministic SQL fixtures matched reference rows and recorded actual binding Tool evidence. Maximum calculated messages 1,995 bytes. No new inference. Evidence: sql-binding-offline-001; V1 original scores unchanged.


Recovered SQL V2 live: twenty attempts without retries, flat 8/10 and HKB 8/10. Complete reference lists 20/20; eighteen schema-accepted templates/binding Tool results, ten successful reads and six abstentions. Two multi-context placeholder-arity failures and two partial-evidence empty-SQL schema failures retained. Actual messages max 1,995 bytes; no native IDs exposed. Evidence: recovered-sql-v2-live-001; comparisons are descriptive across profiles.


Recovered SQL V3 validates an actor selection plan and compiles parameterized SQL with an Agentic Systems Tool. 87 installed-wheel tests and all 20 offline archived-context checks passed, including replay of the action and references from four V2 failures. Zero inference requests. See docs/evidence/recovered-sql-v3-offline-001.


Recovered SQL V3 live acceptance was 10/10 for both flat and HKB over 20 Ollama requests with Agentic Systems 2.1.9. All 20 compiler calls passed, with 14 reads and six abstentions. See docs/evidence/recovered-sql-v3-live-001 for the comparison with V2 and the campaign archive.


Rice Routing V1 distinguishes the current Flat and HKB routes on four of ten new questions offline. Flat passed 10/10 and HKB 6/10 using the shared V3 NL2SQL actor with mocked responses and the real compiler Tool. The 87-test suite passed. See docs/evidence/rice-routing-v1-offline-002/summary.json.


Rice Routing V1 live validation reproduced all 20 offline case/method outcomes. Flat passed 10/10 and HKB 6/10 at both stages. The same V3 actor and compiler ran under Agentic Systems 2.1.9. The live campaigns consumed 20 recovery and 20 SQL requests with zero retries. All 20 SQL inputs, compiled drafts, and observed row sets matched their offline counterparts. See docs/evidence/rice-routing-v1-sql-live-001/comparison.json.


Measure-compatible HKB L3 routing passed Rice Routing V1 offline with Flat 10/10 and HKB 10/10. The unchanged NL2SQL V3 actor used mocked responses, and the compiler ran against the pinned source. The suite passed 90 installed-wheel tests. Evidence is in docs/evidence/rice-routing-v1-offline-004.


Rice Routing V1 with corrected L3 and Ollama passed 10/10 for both methods at retrieval and through the common NL2SQL V3 chain with Agentic Systems 2.1.9. The 40 requests used zero retries. All 20 outcomes matched corrected offline evidence. Per-case inference times and stage stopwatch measurements are in docs/evidence/rice-routing-v1-sql-live-002/comparison.json.


Rice Heldout V1 passed 10/10 per method at retrieval and through the common V3 SQL chain. The 40 Ollama calls used Agentic Systems 2.1.9, five first starts per method per stage, and zero retries. Median paired stage elapsed was 4.15 s for Flat and 4.37 s for HKB. See the ADR and docs/evidence/rice-heldout-v1-sql-live-001/comparison.json for the order-stratified timings and scope. The installed-wheel test suite passed 90 tests before inference.


Rice Expanded V1 offline validation used 17,229 series across seven tables. Flat passed 10/10 and HKB 7/10. Three HKB contexts exceeded the L3 table cap and were blocked upstream. The common V3 SQL path compiled 17 valid fixture plans. The medians for local catalog lookup in the seven common successful cases were 17.39 ms for Flat and 17.29 ms for HKB. Zero live inference requests. See docs/evidence/rice-expanded-v1-offline-001.


Rice Expanded V1 live reproduced Flat 10/10 and HKB 7/10. Three HKB truncations were recorded as upstream failures and consumed no inference or SQL call. Both stages used 17 Ollama calls with Agentic Systems 2.1.9 and zero retries. The seven common successful cases had median paired elapsed times of 2.94 s and 2.98 s for Flat and HKB respectively. The wheel passed 92 tests. See docs/evidence/rice-expanded-v1-sql-live-001/comparison.json.
