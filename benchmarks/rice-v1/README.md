# Rice Reference v1

This initial golden reference is source-grounded, not externally human-adjudicated.
It freezes 10 English questions before model evaluation. All expectations come
from the original GT/QI CSV archives, not HKB artifacts or model output.

- Ground truth: 49,566 rice observations / 891 source-aware series.
- Golden reference: exact, multiple-country/year/context, ambiguous-measure,
  absent-year, incompatible-unit, and incomplete-volume/value cases.
- Manifest pins source ZIP hashes, CSV members, columns, counts, and URLs.
- Every reference row includes source file hash, CSV member, and one-based logical
  data record number. Decimal values and flags/notes retain source text.
- verification.json records independent CSV record rechecks and SQL replay.

The complete source database and JSONL are local artifacts under
runs/ground-truth-004/source.sqlite and observations.jsonl. They are not committed.
Rebuild them with `faostat-qa ground-truth GT.zip QI.zip NEW_DIRECTORY`.

The golden format is method-independent. Series IDs hash native coded identities,
not HKB labels/keys. A separate validated mapping to any retriever representation
is required before scoring. These files are not the synthetic BenchmarkCase demo
format and must not be fed to its evaluate command without that mapping.

Missing observations are scoped to this snapshot. The missing-year case proves
the series exists independently of its absent 1800 record. Incompatible units
leave an identity unresolved. Ambiguous questions must request clarification;
positive cases keep every requested observation. The incomplete comparison must
report available CH4 evidence while leaving production volume/value unresolved.
QI production indices cannot substitute for volume or value. Source evidence
and reference answers must never be included in solver Context.

No model calls were made to build or judge these references. Comparison with a
separate FAOSTAT edition and equivalence to Zenodo remain unverified.
