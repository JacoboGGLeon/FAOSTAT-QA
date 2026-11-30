"""Bounded English rice-metadata requirements; never reads observations or gold."""

import re

PROFILE = "rice-metadata-obligations-v1"


def measure_specs(question):
    text = question.casefold()
    specs = []
    if re.search(r"\b(ch4|methane)\b", text):
        specs.append("ch4")
    if re.search(r"\bco2eq\b", text):
        specs.append("co2eq_ar5" if "ar5" in text else "co2eq")
    if not specs and re.search(r"\bemissions?\b", text):
        specs.append("emissions")
    if re.search(r"\b(index|indices)\b", text):
        gross = bool(re.search(r"\bgross\b", text))
        capita = bool(re.search(r"\bper[ -]capita\b", text))
        if gross:
            specs.append("index_gross")
        if capita:
            specs.append("index_capita")
        if not gross and not capita:
            specs.append("index")
    if re.search(r"\bproduction volume\b", text):
        specs.append("production_volume")
    if re.search(r"\bproduction value\b", text):
        specs.append("production_value")
    if not specs:
        raise ValueError("Question measure is outside the explicit metadata profile")
    return specs


def matches(card, spec, question):
    label = card["element"].casefold()
    text = question.casefold()
    if spec.startswith("index"):
        return (
            "index" in label
            and (
                spec != "index_gross"
                or ("gross" in label and "per capita" not in label)
            )
            and (spec != "index_capita" or "per capita" in label)
        )
    if spec == "production_volume":
        return (
            label in {"production", "production quantity"}
            and card["unit"].casefold() == "t"
        )
    if spec == "production_value":
        return (
            "value" in label and "production" in label and card["unit"].upper() == "USD"
        )
    if "emissions" not in label:
        return False
    if spec == "ch4" and "(ch4)" not in label:
        return False
    if spec.startswith("co2eq") and "co2eq" not in label:
        return False
    if spec == "co2eq_ar5" and "ar5" not in label:
        return False
    # Explicit emission-unit demand; never substitute monetary and physical units.
    explicit = re.search(r"\bin (usd|kt|kg|t)\b", text)
    unit = (
        explicit.group(1) if explicit else "kt" if re.search(r"\bkt\b", text) else None
    )
    return unit is None or card["unit"].casefold() == unit.casefold()


def coverage_groups(question, retrieval, mapping):
    specs = measure_specs(question)
    reverse = {native: alias for alias, native in mapping.items()}
    groups = []
    for entity in retrieval.get("entities", []):
        for spec in specs:
            options = [
                reverse[c["series_id"]]
                for c in retrieval["candidates"]
                if c["series_id"] in reverse
                and c["area_code"] == entity["area_code"]
                and matches(c, spec, question)
            ]
            groups.append({"area": entity["area"], "measure": spec, "options": options})
    if not groups:
        raise ValueError("No explicit entity scope resolved")
    if retrieval["truncated"]:
        raise ValueError(
            "Incomplete retrieval scope cannot establish coverage or ambiguity"
        )
    return groups


def admissible_selection(groups):
    """Metadata policy, not a golden answer or a model-output repair."""
    ambiguous = {i for g in groups if len(g["options"]) > 1 for i in g["options"]}
    available = {g["options"][0] for g in groups if len(g["options"]) == 1}
    missing = {g["measure"] for g in groups if not g["options"]}
    if not groups:
        raise ValueError("An empty obligation scope cannot determine a decision")
    if ambiguous and missing:
        raise ValueError(
            "Mixed ambiguous and missing obligations require clarification support"
        )
    action = (
        "clarify"
        if ambiguous
        else "incomplete"
        if available and missing
        else "select"
        if available
        else "unresolved"
    )
    return {
        "action": action,
        "selected_ids": [] if ambiguous else sorted(available),
        "ambiguity_ids": sorted(ambiguous),
        "unsupported": sorted(missing)
        if action in {"incomplete", "unresolved"}
        else [],
    }


def validate_coverage(decision, groups):
    expected = admissible_selection(groups)
    if decision.action != expected["action"]:
        raise ValueError("Decision action contradicts metadata obligations")
    if set(decision.selected_ids) != set(expected["selected_ids"]):
        raise ValueError(
            "Decision omits or substitutes requested entity/measure coverage"
        )
    if set(decision.ambiguity_ids) != set(expected["ambiguity_ids"]):
        raise ValueError("Decision must preserve all competing metadata alternatives")
    if set(decision.unsupported) != set(expected["unsupported"]):
        raise ValueError(
            "Unsupported fields must name missing measures, not candidate IDs"
        )
    return decision
