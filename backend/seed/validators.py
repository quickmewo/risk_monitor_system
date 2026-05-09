"""
Aggregation level and hierarchy validators for the risk monitoring system.
"""

ALLOWED_HIERARCHIES = {
    "ALL",
    "ALL>app_id",
    "ALL>app_id>app_id+channel",
}


def validate_aggregation_level(agg_level: str, app_id: str, channel: str) -> tuple[bool, str]:
    """
    Returns (is_valid, error_message).
    Rules:
    - ALL: app_id must be ALL, channel must be ALL
    - app_id: app_id must not be ALL, channel must be ALL
    - app_id+channel: app_id must not be ALL, channel must not be ALL
    """
    if agg_level == "ALL":
        if app_id != "ALL":
            return False, f"aggregation_level=ALL requires app_id=ALL, got app_id={app_id!r}"
        if channel != "ALL":
            return False, f"aggregation_level=ALL requires channel=ALL, got channel={channel!r}"
        return True, ""

    elif agg_level == "app_id":
        if app_id == "ALL":
            return False, "aggregation_level=app_id requires app_id to be a specific value, not ALL"
        if channel != "ALL":
            return False, f"aggregation_level=app_id requires channel=ALL, got channel={channel!r}"
        return True, ""

    elif agg_level == "app_id+channel":
        if app_id == "ALL":
            return False, "aggregation_level=app_id+channel requires app_id to be a specific value, not ALL"
        if channel == "ALL":
            return False, "aggregation_level=app_id+channel requires channel to be a specific value, not ALL"
        return True, ""

    else:
        return False, f"Unknown aggregation_level: {agg_level!r}. Must be one of: ALL, app_id, app_id+channel"


def validate_aggregation_hierarchy(hierarchy: str) -> tuple[bool, str]:
    """
    Only allowed values:
    - ALL
    - ALL>app_id
    - ALL>app_id>app_id+channel
    No standalone 'channel' aggregation allowed.
    """
    if not hierarchy or not hierarchy.strip():
        return False, "aggregation_hierarchy cannot be empty"

    h = hierarchy.strip()
    if h in ALLOWED_HIERARCHIES:
        return True, ""

    # Provide a helpful error message
    if "channel" in h and "app_id" not in h:
        return False, f"Standalone 'channel' aggregation is not allowed. Got: {h!r}"

    return False, (
        f"Invalid aggregation_hierarchy: {h!r}. "
        f"Allowed values: {sorted(ALLOWED_HIERARCHIES)}"
    )
