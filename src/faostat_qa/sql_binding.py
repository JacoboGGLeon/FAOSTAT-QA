"""Symbolic SQL parameters: native identities remain outside model output."""

from typing import Literal

import agentic_systems as toolkit
from pydantic import BaseModel, ConfigDict

from .golden_campaign import SQLDraft


class SQLSelectionPlan(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    action: Literal["query", "clarify", "unresolved", "incomplete"]
    parameter_refs: list[str]


class SQLTemplate(SQLSelectionPlan):
    """Legacy V2 actor output."""

    sql: str


def symbolic_input(context):
    bindings = {}
    cards = []
    for i, card in enumerate(context["series_cards"]):
        alias = f"s{i}"
        bindings[alias] = card["series_id"]
        cards.append(
            {"series_ref": alias, **{k: v for k, v in card.items() if k != "series_id"}}
        )
    years = {f"y{i}": year for i, year in enumerate(context["years"])}
    bindings.update(years)
    return {
        **{k: v for k, v in context.items() if k not in {"series_cards", "years"}},
        "series_cards": cards,
        "year_refs": years,
    }, bindings


def required_refs(payload):
    if payload["resolution"] in {"clarify", "unresolved"}:
        return []
    return [c["series_ref"] for c in payload["series_cards"]] + list(
        payload["year_refs"]
    )


def _expected_action(payload):
    return {
        "select": "query",
        "clarify": "clarify",
        "unresolved": "unresolved",
        "incomplete": "incomplete",
    }[payload["resolution"]]


def selection_plan_schema(payload):
    schema = SQLSelectionPlan.model_json_schema()
    refs = required_refs(payload)
    schema["properties"]["parameter_refs"].update(
        minItems=len(refs), maxItems=len(refs), uniqueItems=True
    )
    if refs:
        schema["properties"]["parameter_refs"]["items"]["enum"] = refs
    schema["properties"]["action"]["enum"] = [_expected_action(payload)]
    return schema


def template_schema(payload):
    schema = SQLTemplate.model_json_schema()
    schema["properties"].update(selection_plan_schema(payload)["properties"])
    refs = required_refs(payload)
    if refs:
        schema["properties"]["sql"]["minLength"] = 1
    else:
        schema["properties"]["sql"]["maxLength"] = 0
    return schema


def _validate_refs(plan, payload, bindings):
    refs = required_refs(payload)
    if plan.action != _expected_action(payload):
        raise ValueError("Plan action contradicts recovered resolution")
    if len(plan.parameter_refs) != len(set(plan.parameter_refs)) or set(
        plan.parameter_refs
    ) != set(refs):
        raise ValueError("Plan must bind every recovered series and year exactly once")
    if any(r not in bindings for r in refs):
        raise ValueError("Missing library-owned binding")
    return refs


def bind_template(template, payload, bindings):
    template = SQLTemplate.model_validate(template)
    refs = _validate_refs(template, payload, bindings)
    if bool(template.sql.strip()) != bool(refs):
        raise ValueError("SQL presence contradicts recovered scope")
    return SQLDraft(
        action=template.action,
        sql=template.sql,
        parameters=[bindings[r] for r in template.parameter_refs],
    )


class BindingRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    template: dict
    actor_input: dict
    bindings: dict


@toolkit.tool(input_schema=BindingRequest)
def bind_sql_parameters(request: BindingRequest) -> dict:
    draft = bind_template(request.template, request.actor_input, request.bindings)
    return {"bound_draft": draft.model_dump()}


class CompileRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    plan: SQLSelectionPlan
    actor_input: dict
    bindings: dict[str, str | int]


@toolkit.tool(input_schema=CompileRequest)
def compile_sql_selection(request: CompileRequest) -> dict:
    """Compile a validated selection plan to parameterized SQLite SQL."""
    plan = request.plan
    refs = _validate_refs(plan, request.actor_input, request.bindings)
    if not refs:
        if plan.action not in {"clarify", "unresolved"}:
            raise ValueError("A read plan requires recovered series and years")
        return {
            "bound_draft": SQLDraft(
                action=plan.action, sql="", parameters=[]
            ).model_dump()
        }

    series_refs = {card["series_ref"] for card in request.actor_input["series_cards"]}
    year_refs = request.actor_input["year_refs"]
    series = [
        request.bindings[ref] for ref in plan.parameter_refs if ref in series_refs
    ]
    years = [request.bindings[ref] for ref in plan.parameter_refs if ref in year_refs]
    if (
        not series
        or not years
        or any(not isinstance(value, str) or not value for value in series)
    ):
        raise ValueError(
            "A read plan requires nonempty series IDs and observation years"
        )
    if any(type(value) is not int for value in years) or any(
        request.bindings[ref] != year for ref, year in year_refs.items()
    ):
        raise ValueError("Year bindings must match the recovered observation years")

    # Construct marker counts and parameter order from the same groups.
    series_markers = ", ".join("?" for _ in series)
    year_markers = ", ".join("?" for _ in years)
    sql = (
        f"SELECT row_id FROM observations WHERE series_id IN ({series_markers})"
        f" AND year IN ({year_markers})"
    )
    return {
        "bound_draft": SQLDraft(
            action=plan.action, sql=sql, parameters=series + years
        ).model_dump()
    }
