from __future__ import annotations

import argparse
import json
import tempfile
from pathlib import Path

from .application import build_system
from .contracts import BenchmarkCase
from .corpus import import_hkb_v2
from .evaluation import build_eval, score
from .fixtures import synthetic_fixture
from .retrieval import FlatRetriever, HKBRetriever
from .store import SQLiteObservationStore


def compare(path, case):
    store = SQLiteObservationStore(path)
    if case.snapshot_id != store.snapshot_id:
        raise ValueError("Case/store snapshot mismatch")
    results = {}
    for name, kind in [("flat", FlatRetriever), ("hkb", HKBRetriever)]:
        system = build_system(kind(store.cards), store)
        result = system.run(
            {"question": case.question, "query": case.query.model_dump()}, timeout_s=30
        )
        acceptance = build_eval(system, case, store.snapshot_id).run(timeout_s=30)
        results[name] = {
            "metrics": score(result, case),
            "eval_ok": acceptance.ok,
            "evidence": result.evidence(),
        }
    return {
        "case_id": case.case_id,
        "provenance_status": case.provenance_status,
        "snapshot_id": store.snapshot_id,
        "results": results,
    }


def main():
    parser = argparse.ArgumentParser(prog="faostat-qa")
    sub = parser.add_subparsers(dest="command", required=True)
    demo = sub.add_parser(
        "demo", help="Offline synthetic control: not a real FAOSTAT benchmark result"
    )
    demo.add_argument("--output", type=Path)
    ingest = sub.add_parser("import-hkb-v2")
    ingest.add_argument("snapshot", type=Path)
    ingest.add_argument("database", type=Path)
    evaluate = sub.add_parser("evaluate")
    evaluate.add_argument("database", type=Path)
    evaluate.add_argument("case", type=Path)
    evaluate.add_argument("--output", type=Path)
    for command in ("scaffold", "smoke", "adapter-smoke"):
        experiment = sub.add_parser(command)
        experiment.add_argument("destination", type=Path)
    truth = sub.add_parser("ground-truth")
    truth.add_argument("gt_zip", type=Path)
    truth.add_argument("qi_zip", type=Path)
    truth.add_argument("destination", type=Path)
    verify = sub.add_parser("verify-reference")
    verify.add_argument("reference", type=Path)
    verify.add_argument("gt_zip", type=Path)
    verify.add_argument("qi_zip", type=Path)
    campaign = sub.add_parser("golden-campaign")
    campaign.add_argument("reference", type=Path)
    campaign.add_argument("database", type=Path)
    campaign.add_argument("destination", type=Path)
    campaign.add_argument(
        "--composition", choices=("tool-first", "legacy"), default="tool-first"
    )
    campaign.add_argument("--project-entities", action="store_true")
    campaign.add_argument("--context-only", action="store_true")
    campaign.add_argument("--max-candidates", type=int, default=8)
    campaign.add_argument("--input-budget-bytes", type=int, default=3300)
    sql_campaign = sub.add_parser("recovered-sql-campaign")
    for name in ("reference", "database", "context_root", "destination"):
        sql_campaign.add_argument(name, type=Path)
    sql_campaign.add_argument(
        "--record-rejections",
        action="store_true",
        help="Count rejected retrievals in the result without sending them to SQL",
    )
    for stage in (campaign, sql_campaign):
        stage.add_argument(
            "--free-mode",
            action="store_true",
            help="Use the model window without benchmark candidate or byte caps",
        )
    args = parser.parse_args()
    if args.command == "recovered-sql-campaign":
        from .recovered_sql_campaign import run_recovered_sql_campaign

        print(
            json.dumps(
                run_recovered_sql_campaign(
                    args.reference,
                    args.database,
                    args.context_root,
                    args.destination,
                    record_rejections=args.record_rejections,
                    **({"max_input_bytes": None} if args.free_mode else {}),
                ),
                indent=2,
            )
        )
        return
    if args.command == "golden-campaign":
        if args.composition == "tool-first":
            if args.project_entities:
                parser.error("--project-entities belongs to the legacy composition")
            from .tool_context_campaign import run_tool_context_campaign

            print(
                json.dumps(
                    run_tool_context_campaign(
                        args.reference,
                        args.database,
                        args.destination,
                        max_candidates=None if args.free_mode else args.max_candidates,
                        max_input_bytes=None
                        if args.free_mode
                        else args.input_budget_bytes,
                    ),
                    indent=2,
                )
            )
            return
        from .golden_campaign import run_golden_campaign

        print(
            json.dumps(
                run_golden_campaign(
                    args.reference,
                    args.database,
                    args.destination,
                    project_entities=args.project_entities,
                    context_only=args.context_only,
                ),
                indent=2,
            )
        )
        return
    if args.command == "verify-reference":
        from .reference_validation import verify_ground_truth

        print(
            json.dumps(
                verify_ground_truth(args.reference, [args.gt_zip, args.qi_zip]),
                indent=2,
            )
        )
        return
    if args.command == "ground-truth":
        from .ground_truth import build_ground_truth

        print(
            json.dumps(
                build_ground_truth(args.gt_zip, args.qi_zip, args.destination), indent=2
            )
        )
        return
    if args.command in ("scaffold", "smoke", "adapter-smoke"):
        if args.command == "adapter-smoke":
            from .adapter_experiment import adapter_smoke

            report = adapter_smoke(args.destination)
            print(json.dumps(report, indent=2))
            if not all(
                report[name]["passed"] for name in ("structured", "required-tool")
            ):
                raise SystemExit(1)
            return
        from .experiments import scaffold, smoke

        report = (
            scaffold(args.destination)
            if args.command == "scaffold"
            else smoke(args.destination)
        )
        print(json.dumps(report, indent=2))
        if args.command == "smoke" and not all(
            step["ok"] and step["data"]["passed"] for step in report.values()
        ):
            raise SystemExit(1)
        return
    if args.command == "import-hkb-v2":
        report = import_hkb_v2(args.snapshot, args.database)
    elif args.command == "demo":
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "fixture.sqlite"
            _, _, case = synthetic_fixture(path)
            report = compare(path, case)
    else:
        report = compare(
            args.database,
            BenchmarkCase.model_validate_json(args.case.read_text(encoding="utf-8")),
        )
    text = json.dumps(report, ensure_ascii=False, indent=2)
    if getattr(args, "output", None):
        args.output.write_text(text, encoding="utf-8")
    else:
        print(text)
    if "results" in report and not all(
        r["metrics"]["passed"] and r["eval_ok"] for r in report["results"].values()
    ):
        raise SystemExit(1)
