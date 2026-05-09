"""
DSL parser for analysis_scope_expr field.
"""

ALLOWED_SCOPE_DIMS = {"scene", "os", "customer_group"}


def parse_scope_expr(expr: str | None) -> dict[str, str]:
    """Parse analysis_scope_expr DSL into a dict.

    "ALL" or "" or None -> {}
    "scene=apply" -> {"scene": "apply"}
    "scene=apply;os=Android" -> {"scene": "apply", "os": "Android"}

    Raises ValueError for invalid DSL.
    """
    if expr is None or expr.strip() == "" or expr.strip().upper() == "ALL":
        return {}

    result: dict[str, str] = {}
    pairs = expr.split(";")
    for pair in pairs:
        pair = pair.strip()
        if ":" in pair and "=" not in pair:
            raise ValueError(
                f"Invalid scope expression '{pair}': use '=' not ':' as separator."
            )
        if "," in pair:
            raise ValueError(
                f"Invalid scope expression '{pair}': use ';' not ',' to separate pairs."
            )
        if "=" not in pair:
            raise ValueError(
                f"Invalid scope expression '{pair}': missing '=' separator. "
                f"Use 'dim=value' format."
            )
        key, _, value = pair.partition("=")
        key = key.strip()
        value = value.strip()
        if not key:
            raise ValueError(
                f"Invalid scope expression: empty dimension name in '{pair}'."
            )
        if not value:
            raise ValueError(
                f"Invalid scope expression '{pair}': empty value for dimension '{key}'."
            )
        if key not in ALLOWED_SCOPE_DIMS:
            raise ValueError(
                f"Invalid scope dimension '{key}'. "
                f"Allowed dimensions: {sorted(ALLOWED_SCOPE_DIMS)}."
            )
        result[key] = value

    return result


def scope_match(rule_scope: dict, metric_dims: dict) -> bool:
    """Return True if all dims in rule_scope match metric_dims exactly.
    Empty rule_scope always matches.
    """
    for dim, value in rule_scope.items():
        if metric_dims.get(dim) != value:
            return False
    return True


# Alias matching the Phase 2 spec signature
def parse_scope(expr: str) -> dict:
    """Parse analysis_scope_expr into a filter dict. Alias for parse_scope_expr."""
    return parse_scope_expr(expr)
