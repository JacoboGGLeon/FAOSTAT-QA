"""Symbolic SQL parameters: native identities remain outside model output."""

from typing import Literal

import agentic_systems as toolkit
from pydantic import BaseModel, ConfigDict

from .golden_campaign import SQLDraft


class SQLTemplate(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    action: Literal["query", "clarify", "unresolved", "incomplete"]
    sql: str
    parameter_refs: list[str]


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


def template_schema(payload):
    schema = SQLTemplate.model_json_schema()
    refs = required_refs(payload)
    schema["properties"]["parameter_refs"].update(
        minItems=len(refs), maxItems=len(refs), uniqueItems=True
    )
    if refs:
        schema["properties"]["parameter_refs"]["items"]["enum"] = refs
    schema["properties"]["action"]["enum"] = [
        {
            "select": "query",
            "clarify": "clarify",
            "unresolved": "unresolved",
            "incomplete": "incomplete",
        }[payload["resolution"]]
    ]
    if refs:
        schema["properties"]["sql"]["minLength"] = 1
    else:
        schema["properties"]["sql"]["maxLength"] = 0
    return schema


def bind_template(template, payload, bindings):
    template = SQLTemplate.model_validate(template)
    expected = {
        "select": "query",
        "clarify": "clarify",
        "unresolved": "unresolved",
        "incomplete": "incomplete",
    }[payload["resolution"]]
    refs = required_refs(payload)
    if template.action != expected:
        raise ValueError("Template action contradicts recovered resolution")
    if len(template.parameter_refs) != len(set(template.parameter_refs)) or set(
        template.parameter_refs
    ) != set(refs):
        raise ValueError(
            "Template must bind every recovered series and year exactly once"
        )
    if any(r not in bindings for r in refs):
        raise ValueError("Missing library-owned binding")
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
