# Validation scope

Target SDK: agentic-systems==2.1.9. Reviewed wheel SHA-256:
`c0e8f7046dd4a839225f2673de8d5cceecef7d8ba7cecbc00bd706fa5311c233`.
The matching authoring skill is installed in `.agents/skills/agentic-systems`.

16 local tests passed on Python 3.14, including an installed-wheel run. Wheel and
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

Not run: SDK ollama-runtime actor inference, embedding ranking, language-generated QuerySpec/SQL,
Athena/ADA integration and the full original corpus. The first experiment uses
frozen QuerySpecs. Returning observed rows is the initial answer contract;
aggregation, country eligibility and derived calculations need explicit case rules.
