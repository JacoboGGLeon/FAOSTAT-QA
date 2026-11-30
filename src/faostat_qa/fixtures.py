from __future__ import annotations

from pathlib import Path

from .contracts import BenchmarkCase, Measure, Observation, QuerySpec, SeriesCard
from .store import create_database


def synthetic_fixture(path: Path):
    """Contract fixture only. These values are NOT FAOSTAT observations."""
    cards = (
        SeriesCard(
            series_key="rice-fao",
            context="GT",
            area_code="2",
            item="Rice Cultivation",
            element="Emissions (CH4)",
            unit="kt",
            source_code="3050",
        ),
        SeriesCard(
            series_key="rice-unfccc",
            context="GT",
            area_code="2",
            item="Rice Cultivation",
            element="Emissions (CH4)",
            unit="kt",
            source_code="3051",
        ),
        SeriesCard(
            series_key="rice-index",
            context="QI",
            area_code="2",
            item="Rice",
            element="Production Index",
            unit="index",
        ),
    )
    rows = (
        Observation(
            observation_id="synthetic-fao-2005",
            series_key="rice-fao",
            year=2005,
            value="3.5",
            provenance=({"fixture": "synthetic", "row": 1},),
        ),
        Observation(
            observation_id="synthetic-unfccc-2005",
            series_key="rice-unfccc",
            year=2005,
            value="10.0",
            provenance=({"fixture": "synthetic", "row": 2},),
        ),
    )
    create_database(path, "synthetic-v1", cards, rows)
    query = QuerySpec(
        measures=(
            Measure(
                name="methane",
                item="Rice Cultivation",
                element="Emissions (CH4)",
                unit="kt",
                contexts=("GT",),
                source_code="3050",
            ),
        ),
        entities=("2",),
        years=(2005,),
    )
    case = BenchmarkCase(
        case_id="synthetic-rice",
        question="Synthetic fixture: rice methane, source FAO, 2005",
        snapshot_id="synthetic-v1",
        query=query,
        expected_contexts=("GT",),
        expected_series=("rice-fao",),
        expected_rows=(rows[0],),
        expected_status="complete",
        provenance_status="synthetic",
        reference_sql="SELECT row_json FROM observations WHERE series_key='rice-fao' AND year=2005",
    )
    return cards, rows, case
