"""Member journey summaries from the existing dated tracking data."""

def progress_overview(progress, requested_week, all_weeks=()):
    """Only started, published weeks are supplied by the caller."""
    ordered = sorted(progress, key=lambda entry: entry[0]["week_number"])
    selected = next(
        (entry for entry in ordered if str(entry[0]["week_number"]) == str(requested_week)),
        ordered[-1] if ordered else None,
    )
    elapsed = [day for _, summary, _ in ordered for day in summary["days"] if not day["future"]]
    opened = {week["week_number"] for week, _, _ in ordered}
    phases = {}
    for week in sorted(all_weeks, key=lambda w: w["week_number"]):
        phase = week.get("phase")
        if not phase:
            continue
        group = phases.setdefault(phase, {"name": phase, "first": week["week_number"],
                                          "last": week["week_number"], "opened": 0, "total": 0})
        group["last"] = week["week_number"]
        group["total"] += 1
        group["opened"] += int(week["week_number"] in opened)
    return {
        "phases": list(phases.values()),
        "weeks": [week for week, _, _ in ordered],
        "selected": selected,
        "days_logged": sum(day.get("updates", 0) > 0 for day in elapsed),
        "completed": sum(day["done"] for day in elapsed),
    }
