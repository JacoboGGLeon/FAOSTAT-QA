"""Bounded acceptance of the public ollama-runtime/native actor route."""

import hashlib
import json
import sqlite3
import threading
import time
from contextlib import closing, contextmanager
from pathlib import Path
from urllib.request import urlopen

import agentic_systems as toolkit

from .experiments import StructuredQuery
from .ollama import LANGUAGE_MODEL

_TRANSPORT_LOCK = threading.Lock()


@contextmanager
def metered_transport(root, cap=2, max_message_bytes=None):
    """Exclusive synchronous HTTPX scope; count each actual transport attempt."""
    import httpx

    with _TRANSPORT_LOCK:
        original = httpx.HTTPTransport.handle_request

        def handle(transport, request):
            if str(request.url) != "http://127.0.0.1:11434/v1/chat/completions":
                raise RuntimeError("Unapproved inference route")
            payload = json.loads(request.content)
            if (
                max_message_bytes is not None
                and len(json.dumps(payload.get("messages", [])).encode("utf-8"))
                > max_message_bytes
            ):
                raise RuntimeError(
                    "Actual actor messages exceed the bounded input budget"
                )
            if payload.get("model") != LANGUAGE_MODEL:
                raise RuntimeError("Unapproved model")
            with closing(sqlite3.connect(root / "budget.sqlite")) as db, db:
                db.execute(
                    "CREATE TABLE IF NOT EXISTS attempts(id INTEGER PRIMARY KEY, started REAL)"
                )
                db.execute("BEGIN IMMEDIATE")
                count = db.execute("SELECT COUNT(*) FROM attempts").fetchone()[0]
                if count >= cap:
                    raise RuntimeError("Persistent transport budget exhausted")
                attempt = count + 1
                db.execute("INSERT INTO attempts VALUES (?,?)", (attempt, time.time()))
            evidence = root / "evidence"
            (evidence / f"transport-{attempt}.request.json").write_text(
                json.dumps(payload, indent=2), encoding="utf-8"
            )
            request.extensions["timeout"] = {
                "connect": 5,
                "read": 120,
                "write": 30,
                "pool": 5,
            }
            try:
                response = original(transport, request)
                response.read()
                (evidence / f"transport-{attempt}.response.json").write_text(
                    json.dumps(
                        {"status": response.status_code, "body": response.text},
                        indent=2,
                    ),
                    encoding="utf-8",
                )
                return response
            except Exception as exc:
                (evidence / f"transport-{attempt}.error.json").write_text(
                    json.dumps({"type": type(exc).__name__, "message": str(exc)}),
                    encoding="utf-8",
                )
                raise

        httpx.HTTPTransport.handle_request = handle
        try:
            yield
        finally:
            httpx.HTTPTransport.handle_request = original


def adapter_smoke(destination, request_cap=3):
    if toolkit.__version__ != "2.1.9":
        raise ValueError("SDK 2.1.9 required")
    root = Path(destination)
    root.mkdir(parents=True, exist_ok=False)
    (root / "evidence").mkdir()
    with urlopen("http://127.0.0.1:11434/api/tags", timeout=10) as response:
        inventory = json.load(response)
    digest = next(
        m["digest"] for m in inventory["models"] if m["name"] == LANGUAGE_MODEL
    )
    config = {
        "sdk": "2.1.9",
        "provider": "ollama-runtime",
        "framework": "native",
        "model": LANGUAGE_MODEL,
        "digest": digest,
        "endpoint": "http://127.0.0.1:11434/v1",
        "request_cap": request_cap,
        "schema": StructuredQuery.model_json_schema(),
        "stages": {"structured": {"max_turns": 1}, "required-tool": {"max_turns": 2}},
        "runtime_limits": {
            "max_retries": 0,
            "max_tool_calls": 1,
            "max_tokens": 512,
            "max_concurrency": 1,
            "timeout_s": 150,
        },
    }
    (root / "frozen.json").write_text(json.dumps(config, indent=2), encoding="utf-8")

    @toolkit.tool
    def record_query(item: str, element: str, unit: str, year: int) -> dict:
        """Record the query dimensions after strict local validation."""
        return StructuredQuery(
            item=item, element=element, unit=unit, year=year
        ).model_dump()

    runtime = toolkit.runtime(
        provider="ollama-runtime",
        model=LANGUAGE_MODEL,
        endpoint=config["endpoint"],
        timeout_s=150,
        max_retries=0,
        max_turns=1,
        max_tool_calls=1,
        max_tokens=512,
        max_concurrency=1,
    )
    structured = toolkit.Agent(
        "structured_adapter",
        runtime=runtime,
        framework=toolkit.framework("native"),
        instructions="Extract the requested dimensions. Respond in American English using JSON only.",
        contract={"output_schema": StructuredQuery.model_json_schema()},
    )
    tool_runtime = toolkit.runtime(
        provider="ollama-runtime",
        model=LANGUAGE_MODEL,
        endpoint=config["endpoint"],
        timeout_s=150,
        max_retries=0,
        max_turns=2,
        max_tool_calls=1,
        max_tokens=512,
        max_concurrency=1,
    )
    recorder = toolkit.Agent(
        "required_tool_adapter",
        runtime=tool_runtime,
        framework=toolkit.framework("native"),
        skills=(toolkit.skill(name="query_dimensions", tools=(record_query,)),),
        instructions="Call record_query with the dimensions from the user question. Do not answer without executing the tool.",
        policy={"tool_choice": "required"},
        contract={
            "tool_expectation": {
                "all_of": ["record_query"],
                "allowed": ["record_query"],
                "min_count": 1,
            },
            "completion": "when_required_tools_satisfied",
            "failure_policy": "no_unresolved",
        },
    )
    question = {
        "question": "Extract: item Rice Cultivation; element Emissions (CH4); unit kt; year 2005."
    }
    expected = {
        "item": "Rice Cultivation",
        "element": "Emissions (CH4)",
        "unit": "kt",
        "year": 2005,
    }
    summary = {}
    with metered_transport(root, cap=request_cap):
        for name, agent in [("structured", structured), ("required-tool", recorder)]:
            started = time.perf_counter()
            result = agent.run(question, timeout_s=150)
            (root / "evidence" / f"{name}.run.json").write_text(
                json.dumps(result.evidence(), indent=2), encoding="utf-8"
            )
            events = [event for run in result.walk() for event in run.tool_events]
            if name == "structured":
                try:
                    passed = (
                        result.ok
                        and StructuredQuery.model_validate(result.data).model_dump()
                        == expected
                    )
                except Exception:
                    passed = False
            else:
                passed = result.ok and any(
                    e.name == "record_query"
                    and e.ok
                    and e.input == expected
                    and e.output == expected
                    for e in events
                )
            passed = passed and result.check_invariants().ok
            summary[name] = {
                "passed": passed,
                "result_ok": result.ok,
                "seconds": time.perf_counter() - started,
                "invariants": result.check_invariants().to_dict(),
            }
            (root / "summary.json").write_text(
                json.dumps(summary, indent=2), encoding="utf-8"
            )
    with closing(sqlite3.connect(root / "budget.sqlite")) as db:
        summary["transport_attempts"] = db.execute(
            "SELECT COUNT(*) FROM attempts"
        ).fetchone()[0]
    (root / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    hashes = {
        p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in root.rglob("*.json")
    }
    (root / "checksums.json").write_text(json.dumps(hashes, indent=2), encoding="utf-8")
    return summary
