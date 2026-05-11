"""
Parent-child suppression logic for AlertEvents.

Hierarchy: ALL > app_id > app_id+channel

Suppression rules:
  - Parent P0 suppresses child P1  → child.suppressed_by_event_id = parent.id
  - Parent P0 suppresses child P0  → child.suppressed_by_event_id = parent.id
  - Parent P1 suppresses child P1  → child.suppressed_by_event_id = parent.id
  - Parent P1 does NOT suppress child P0 (child P0 is independent)
    → parent.independent_child_note is updated instead
"""
from __future__ import annotations

# Ordered list of aggregation levels; index determines parent-child relationship.
_HIERARCHY: list[str] = ["ALL", "app_id", "app_id+channel"]


def _parent_level(child_level: str) -> str | None:
    """Return the aggregation level one step above child_level, or None."""
    try:
        idx = _HIERARCHY.index(child_level)
    except ValueError:
        return None
    if idx == 0:
        return None
    return _HIERARCHY[idx - 1]


def _event_group_key(event) -> tuple:
    """Key that must match between parent and child (everything except aggregation_level)."""
    return (
        event.object_type,
        event.object_code,
        event.metric_code,
        event.country,
        event.scene,
        event.os,
        event.customer_group,
        event.stat_date,
        event.granularity,
        event.rule_code,
    )


async def apply_suppression(events: list, session) -> None:
    """
    Evaluate parent-child suppression across the provided list of AlertEvents.
    Modifies suppressed_by_event_id and independent_child_note in-place, then commits.

    events: list of AlertEvent objects already persisted in DB (have .id set).
    """
    if not events:
        return

    # Index events by (group_key, aggregation_level) for fast lookup
    # Multiple events can share the same group_key + aggregation_level (different app_id etc.)
    # We build a mapping: group_key -> {agg_level -> [event, ...]}
    from collections import defaultdict

    index: dict[tuple, dict[str, list]] = defaultdict(lambda: defaultdict(list))
    for ev in events:
        gk = _event_group_key(ev)
        index[gk][ev.aggregation_level].append(ev)

    for gk, level_map in index.items():
        for child_agg_level, child_events in level_map.items():
            parent_agg_level = _parent_level(child_agg_level)
            if parent_agg_level is None:
                continue  # ALL has no parent

            parent_events = level_map.get(parent_agg_level, [])
            if not parent_events:
                continue

            for child in child_events:
                # Find the matching parent: same app_id if child is app_id+channel,
                # or any parent at the ALL level.
                parent = _find_matching_parent(child, parent_events, child_agg_level)
                if parent is None:
                    continue

                _apply_pair(parent, child)

    await session.commit()


def _find_matching_parent(child, parent_events: list, child_agg_level: str):
    """
    Find the parent event that corresponds to this child.

    - child at app_id+channel level → parent at app_id level must share app_id
    - child at app_id level         → parent at ALL level (any parent matches)
    """
    if child_agg_level == "app_id+channel":
        # Parent must have the same app_id
        for p in parent_events:
            if p.app_id == child.app_id:
                return p
        return None
    else:
        # child is app_id; parent is ALL — just take the first (should be only one)
        return parent_events[0] if parent_events else None


def _apply_pair(parent, child) -> None:
    """Apply suppression logic between one parent and one child event."""
    p_level = parent.level   # P0 or P1
    c_level = child.level    # P0 or P1

    if p_level == "P0":
        # Parent P0 suppresses both child P0 and child P1
        child.suppressed_by_event_id = parent.id

    elif p_level == "P1":
        if c_level == "P1":
            # Parent P1 suppresses child P1
            child.suppressed_by_event_id = parent.id
        else:
            # Parent P1 does NOT suppress child P0 — note it on the parent
            note = f"Independent child P0 event id={child.id} at {child.aggregation_level}"
            if parent.independent_child_note:
                parent.independent_child_note += f"; {note}"
            else:
                parent.independent_child_note = note
