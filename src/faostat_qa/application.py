from __future__ import annotations

from time import perf_counter

import agentic_systems as toolkit
import pydantic

from .contracts import Execution, QuerySpec, Retrieval, SQLPlan
from .store import build_sql


class QueryInput(pydantic.BaseModel):
    query: QuerySpec


class RetrievalOutput(pydantic.BaseModel):
    retrieval: Retrieval
    retrieval_seconds: float


class PlanInput(QueryInput):
    retrieval: Retrieval


class PlanOutput(pydantic.BaseModel):
    sql_plan: SQLPlan
    selected_keys: tuple[str, ...]
    sql_seconds: float


class ExecuteInput(QueryInput):
    sql_plan: SQLPlan
    selected_keys: tuple[str, ...]


class ExecuteOutput(pydantic.BaseModel):
    execution: Execution
    execution_seconds: float


class AnswerInput(pydantic.BaseModel):
    retrieval: Retrieval
    execution: Execution


class AnswerOutput(pydantic.BaseModel):
    answer_status: str
    answer: dict


class QAState(pydantic.BaseModel):
    question: str
    query: QuerySpec
    retrieval: Retrieval | None = None
    retrieval_seconds: float | None = None
    sql_plan: SQLPlan | None = None
    selected_keys: tuple[str, ...] = ()
    sql_seconds: float | None = None
    execution: Execution | None = None
    execution_seconds: float | None = None
    answer_status: str | None = None
    answer: dict | None = None


def build_system(retriever, store):
    """Frozen-QuerySpec experiment. Original-question model parsing is a separate profile."""

    @toolkit.tool(input_schema=QueryInput, output_schema=RetrievalOutput)
    def retrieve(request: QueryInput) -> dict:
        start = perf_counter()
        result = retriever.retrieve(request.query)
        return {"retrieval": result, "retrieval_seconds": perf_counter() - start}

    @toolkit.tool(input_schema=PlanInput, output_schema=PlanOutput)
    def construct_sql(request: PlanInput) -> dict:
        start = perf_counter()
        keys = tuple(
            sorted(
                {
                    s.candidates[0].series_key
                    for s in request.retrieval.selections
                    if s.status == "resolved"
                }
            )
        )
        return {
            "sql_plan": build_sql(keys, request.query.years),
            "selected_keys": keys,
            "sql_seconds": perf_counter() - start,
        }

    @toolkit.tool(input_schema=ExecuteInput, output_schema=ExecuteOutput)
    def execute(request: ExecuteInput) -> dict:
        start = perf_counter()
        result = store.execute(
            request.sql_plan, request.selected_keys, request.query.years
        )
        return {"execution": result, "execution_seconds": perf_counter() - start}

    @toolkit.tool(input_schema=AnswerInput, output_schema=AnswerOutput)
    def answer(request: AnswerInput) -> dict:
        pending = [
            {"measure": s.measure, "entity": s.entity, "status": s.status}
            for s in request.retrieval.selections
            if s.status != "resolved"
        ]
        status = (
            "incomplete"
            if pending
            or request.execution.missing_observations
            or request.execution.conflict_periods
            else "complete"
        )
        return {
            "answer_status": status,
            "answer": {
                "status": status,
                "pending_identities": pending,
                "missing_observations": request.execution.missing_observations,
                "conflict_periods": request.execution.conflict_periods,
                "observations": [row.model_dump() for row in request.execution.rows],
            },
        }

    retrieval_skill = toolkit.skill(
        name="tabular_retrieval",
        tools=(retrieve,),
        instructions="Preserve source identities, units and selection evidence.",
    )
    sql_skill = toolkit.skill(
        name="authorized_sql",
        tools=(construct_sql,),
        instructions="Use the common parameterized SQL builder.",
    )
    retrieval_graph = toolkit.Graph(QAState)
    retrieval_graph.add_node("retrieve", retrieve)
    retrieval_graph.add_edge(toolkit.START, "retrieve")
    retrieval_graph.add_edge("retrieve", toolkit.END)
    context_agent = toolkit.Agent(
        "NL2Context", graph=retrieval_graph, skills=(retrieval_skill,)
    )
    sql_graph = toolkit.Graph(QAState)
    sql_graph.add_node("construct_sql", construct_sql)
    sql_graph.add_edge(toolkit.START, "construct_sql")
    sql_graph.add_edge("construct_sql", toolkit.END)
    sql_agent = toolkit.Agent("NL2SQL_frozen", graph=sql_graph, skills=(sql_skill,))
    graph = toolkit.Graph(QAState)
    for name, node in [
        ("nl2context", context_agent),
        ("nl2sql", sql_agent),
        ("execute", execute),
        ("answer", answer),
    ]:
        graph.add_node(name, node)
    for source, target in [
        (toolkit.START, "nl2context"),
        ("nl2context", "nl2sql"),
        ("nl2sql", "execute"),
        ("execute", "answer"),
        ("answer", toolkit.END),
    ]:
        graph.add_edge(source, target)
    return toolkit.System(
        "FAOSTAT-QA",
        graph=graph,
        context=toolkit.Context(
            {
                "snapshot_id": store.snapshot_id,
                "engine": "sqlite",
                "profile": "frozen-query-spec",
            },
            sources=(store.snapshot_id,),
        ),
    )
