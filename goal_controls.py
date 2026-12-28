"""Resolve visible, unique controls without generating coordinates or a route."""

# Only these non-mutating entry labels are eligible for automatic discovery,
# and only when a matching destination was explicitly requested.
_ENTRIES = {
    "results": {"filters", "filter", "refine search", "search filters"},
    "search results": {"filters", "filter", "refine search", "search filters"},
    "结果": {"筛选", "筛选条件", "条件筛选"},
    "搜索结果": {"筛选", "筛选条件", "条件筛选"},
    "settings": {"preferences", "customize"},
    "设置": {"偏好设置", "个性化"},
}


def entry_candidates(planner, items, history):
    if (history or not planner.criteria or planner.completed
            or any(c.text in planner.criteria or c.text in planner.criteria.values() for c in items)):
        return []
    labels = _ENTRIES.get(planner.terminal, ())
    return [c for c in items if c.text in labels]


def choose_setting(criteria, completed, items):
    """One visible setting, or an unambiguous stack of labelled sections.

    All visible headings/values must be unique, in the same column and in
    their own vertical intervals. Reject partial groups, swaps and ties.
    The screen order determines the next tap, never the goal's clause order.
    """
    headers = sorted((c for c in items if c.text in criteria), key=lambda c: c.y)
    if not headers or len({c.text for c in headers}) != len(headers):
        return None
    # A value from another pending section with no corresponding heading
    # is evidence of a partially observed form, not a single-setting page.
    visible = {header.text for header in headers}
    orphaned = {v for k, v in criteria.items() if k not in visible and k not in completed}
    if any(c.text in orphaned and c.text not in {criteria[k] for k in visible} for c in items):
        return None
    if len(headers) == 1:
        key = headers[0].text
        choices = [c for c in items if c.text == criteria[key]]
        if key not in completed and len(choices) == 1 and choices[0].text not in criteria:
            if choices[0].y <= headers[0].y:
                return None
            return choices[0]
        return None
    if len(set(criteria.values())) != len(criteria):
        return None
    next_choice = None
    for index, heading in enumerate(headers):
        lower = headers[index+1].y if index+1 < len(headers) else 1000
        if lower - heading.y < 40 or abs(heading.x - headers[0].x) > 150:
            return None
        if heading.text in completed:
            continue
        choices = [c for c in items if c.text == criteria[heading.text]]
        if len(choices) != 1:
            return None
        option = choices[0]
        if (option.text in criteria or abs(option.x - heading.x) > 200
                or not heading.y + 12 < option.y < lower - 12):
            return None
        if next_choice is None:
            next_choice = option
    return next_choice
