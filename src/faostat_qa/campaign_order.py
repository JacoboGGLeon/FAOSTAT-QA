"""Case pairing shared by the two benchmark stages."""


def method_order(case, stage):
    order = case.get(f"{stage}_order", ("flat", "hkb"))
    if not isinstance(order, (list, tuple)) or sorted(order) != ["flat", "hkb"]:
        raise ValueError(f"Invalid {stage} order for {case['case_id']}")
    return order
