from __future__ import annotations

from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Measure(Contract):
    name: str
    item: str
    element: str
    unit: str
    contexts: tuple[str, ...] = ()
    source_code: str | None = None


class QuerySpec(Contract):
    measures: tuple[Measure, ...] = Field(min_length=1)
    entities: tuple[str, ...] = Field(min_length=1)
    years: tuple[int, ...] = Field(min_length=1)
    require_full_coverage: bool = True

    @model_validator(mode="after")
    def unique_dimensions(self):
        if len({m.name for m in self.measures}) != len(self.measures):
            raise ValueError("Measure names must be unique")
        if len(set(self.entities)) != len(self.entities) or len(set(self.years)) != len(
            self.years
        ):
            raise ValueError("Entities and years must be unique")
        return self


class SeriesCard(Contract):
    series_key: str
    context: str
    area_code: str
    item: str
    element: str
    unit: str
    source_code: str | None = None
    metadata: dict = Field(default_factory=dict)


class Selection(Contract):
    measure: str
    entity: str
    status: Literal["resolved", "unresolved_series", "ambiguous_series"]
    candidates: tuple[SeriesCard, ...]
    trace: tuple[str, ...]


class Retrieval(Contract):
    selections: tuple[Selection, ...]
    candidates_examined: int
    contexts_selected: tuple[str, ...]


class Observation(Contract):
    observation_id: str
    series_key: str
    year: int
    value: str | None
    flag: str | None = None
    note: str | None = None
    status: Literal["ok", "conflict"] = "ok"
    provenance: tuple[dict, ...] = Field(min_length=1)

    @field_validator("value")
    @classmethod
    def finite_decimal(cls, value):
        from decimal import Decimal

        if value is not None and not Decimal(value).is_finite():
            raise ValueError("Observation value must be a finite decimal or null")
        return value


class SQLPlan(Contract):
    sql: str
    parameters: tuple[str | int, ...]


class Execution(Contract):
    rows: tuple[Observation, ...]
    missing_observations: tuple[tuple[str, int], ...]
    conflict_periods: tuple[tuple[str, int], ...]
    engine: str = "sqlite"


class Retriever(Protocol):
    def retrieve(self, query: QuerySpec) -> Retrieval: ...


class ObservationStore(Protocol):
    snapshot_id: str
    cards: tuple[SeriesCard, ...]

    def execute(
        self, plan: SQLPlan, keys: tuple[str, ...], years: tuple[int, ...]
    ) -> Execution: ...


class BenchmarkCase(Contract):
    case_id: str
    question: str
    snapshot_id: str
    query: QuerySpec
    expected_contexts: tuple[str, ...]
    expected_series: tuple[str, ...]
    expected_rows: tuple[Observation, ...]
    expected_status: Literal["complete", "incomplete"]
    reference_sql: str | None = None
    retrieval_difficulty: str = "exact"
    sql_complexity: str = "selection"
    provenance_status: Literal[
        "synthetic", "independently_validated", "pending_independent_validation"
    ]
