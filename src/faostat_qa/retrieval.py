from __future__ import annotations

from collections import defaultdict

from .contracts import QuerySpec, Retrieval, Selection, SeriesCard


class FlatRetriever:
    """Strong flat baseline: search each measure, then filter entity/unit/source/context."""

    def __init__(self, cards: tuple[SeriesCard, ...]):
        self.cards = cards

    def pool(self, measure):
        return self.cards, ("flat catalogue",)

    def retrieve(self, query: QuerySpec) -> Retrieval:
        selections = []
        examined = 0
        selected_contexts = set()
        for measure in query.measures:
            pool, trace = self.pool(measure)
            # Entity lookups share the per-measure scan; count each inspected card once.
            examined += len(pool)
            matches = [
                card
                for card in pool
                if card.item.casefold() == measure.item.casefold()
                and card.element.casefold() == measure.element.casefold()
                and card.unit == measure.unit
                and (not measure.contexts or card.context in measure.contexts)
                and (
                    measure.source_code is None
                    or card.source_code == measure.source_code
                )
            ]
            for entity in query.entities:
                candidates = tuple(
                    sorted(
                        (card for card in matches if card.area_code == entity),
                        key=lambda c: c.series_key,
                    )
                )
                status = (
                    "resolved"
                    if len(candidates) == 1
                    else "unresolved_series"
                    if not candidates
                    else "ambiguous_series"
                )
                selected_contexts.update(card.context for card in candidates)
                selections.append(
                    Selection(
                        measure=measure.name,
                        entity=entity,
                        status=status,
                        candidates=candidates,
                        trace=(
                            *trace,
                            "exact measure, entity, unit and source filters",
                        ),
                    )
                )
        return Retrieval(
            selections=tuple(selections),
            candidates_examined=examined,
            contexts_selected=tuple(sorted(selected_contexts)),
        )


class HKBRetriever(FlatRetriever):
    """L3 context selection followed by the same L2 matching as the flat baseline."""

    def __init__(self, cards: tuple[SeriesCard, ...]):
        super().__init__(cards)
        self.contexts = defaultdict(list)
        for card in cards:
            self.contexts[card.context].append(card)

    def pool(self, measure):
        contexts = measure.contexts or tuple(sorted(self.contexts))
        return tuple(
            card for context in contexts for card in self.contexts.get(context, ())
        ), (
            "L3 contexts: " + ", ".join(contexts),
            "L2 identities within selected contexts",
        )
