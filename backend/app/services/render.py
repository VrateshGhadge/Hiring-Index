import html
import re

from app.models.brief import Brief
from app.services.report_facts import pay_text


def brief_to_json(brief: Brief) -> str:
    return brief.model_dump_json(indent=2)


def inline(value: str) -> str:
    text = html.escape(" ".join(value.split()), quote=False)
    return re.sub(r"([\\`*_\[\]|])", r"\\\1", text)


def bullets(values: list[str]) -> list[str]:
    return [f"- {inline(value)}" for value in values]


def counted(n: int, singular: str, plural: str | None = None) -> str:
    return f"{n:,} {singular if n == 1 else plural or singular + 's'}"


def brief_to_markdown(brief: Brief) -> str:
    stats = brief.stats
    demand, pay = stats.demand, stats.compensation
    notes, rec = brief.run_notes, brief.recommendation
    location = brief.request.city or brief.request.region or brief.request.location_text
    title = inline(brief.request.role or "Requested role")
    if location:
        title += f" in {inline(location)}"
    rows = [f"# Market brief for {title}", ""]
    if stats.synthetic:
        rows += ["> **Synthetic fixture data**", ""]
    rows += [
        inline(brief.summary),
        "",
        "## Hiring outlook",
        "",
        f"**{brief.outlook.rating}**",
        "",
        inline(brief.outlook.reason),
        "",
        "## Key numbers",
        "",
        "| Measure | Value |",
        "| --- | ---: |",
        f"| Relevant postings | {demand.postings_n:,} |",
        f"| Postings in the last 7 days | {demand.last_7_days_n:,} |",
        f"| Postings in the last 30 days | {demand.last_30_days_n:,} |",
        f"| Pay disclosure | {pay.disclosure_rate:.1%} ({counted(pay.disclosed_n, 'posting')}) |",
        f"| Usable pay observations | {pay.usable_n:,} |",
    ]
    for label, value in (
        ("Median pay", pay.median),
        ("25th percentile", pay.p25),
        ("75th percentile", pay.p75),
    ):
        formatted = "Unavailable" if value is None else pay_text(value, pay.currency, pay.period)
        rows.append(f"| {label} | {formatted} |")
    rows += ["", "## Insights", ""]
    for insight in brief.insights:
        rows.append(
            f"- {inline(insight.text)} **{insight.confidence} confidence** "
            f"(n={insight.n:,}, evidence `{insight.stat_id}`)"
        )
        if insight.confidence_note:
            rows.append(f"  {inline(insight.confidence_note)}")
    rows += ["", "## Recommendation", "", f"**{inline(rec.job_title)}**", "", inline(rec.rationale)]
    if rec.salary_band:
        low = pay_text(rec.salary_band.minimum, rec.currency, rec.period)
        high = pay_text(rec.salary_band.maximum, rec.currency, rec.period)
        rows += ["", f"Suggested pay band from {low} to {high}."]
    elif rec.salary_reason:
        rows += ["", inline(rec.salary_reason)]
    if rec.must_have_skills:
        rows += ["", "Core skills include " + inline(", ".join(rec.must_have_skills)) + "."]
    if rec.nice_to_have_skills:
        rows += ["", "Optional skills include " + inline(", ".join(rec.nice_to_have_skills)) + "."]

    rows += ["", "## Skills", ""]
    rows += [
        f"- {inline(item.name)} in {counted(item.count, 'posting')} ({item.share:.1%})"
        for item in stats.skills
    ] or ["No skill mentions were identified."]
    rows += ["", "## Employers", ""]
    rows += [
        f"- {inline(item.name)} with {counted(item.count, 'posting')} ({item.share:.1%})"
        + (" (staffing or recruiting)" if item.is_staffing_agency else "")
        for item in stats.employers
    ] or ["Employer names were unavailable."]
    rows += [
        "",
        "## Run notes",
        "",
        f"- Source includes {inline(notes.source)}.",
        f"- Fetched {notes.postings_fetched:,}, removed {notes.postings_removed:,}, "
        f"and analysed {counted(notes.postings_analysed, 'posting')}.",
        f"- Kept {counted(notes.outside_market_n, 'neighboring posting')} "
        "outside the market statistics.",
        f"- Executed {counted(notes.query_count, 'search call')} "
        f"across {counted(len(notes.locations), 'area')}.",
        f"- Finished in {notes.duration_ms / 1000:,.2f} seconds.",
    ]
    if notes.locations:
        rows += bullets(["Search areas were " + ", ".join(notes.locations) + "."])
    rows += [
        f"- {inline(reason.replace('_', ' ').capitalize())} "
        f"accounted for {counted(count, 'posting')}."
        for reason, count in sorted(notes.removal_reasons.items())
        if count and reason != "outside_market"
    ]
    rows += [
        f"- {inline(item.question)} **Applied answer** {inline(item.answer or 'Skipped')}"
        for item in notes.qa_log
    ]
    if notes.answers and notes.answers.free_text:
        rows += bullets(["Additional answer was " + notes.answers.free_text])
    for step in notes.broaden_log:
        changes = [*step.added_titles]
        if step.widened_location:
            changes.append(step.widened_location)
        changes.append(f"last {step.new_max_days_old} days")
        rows += bullets(
            [f"Search pass {step.attempt} used " + ", ".join(changes) + f". {step.reason}"]
        )
    rows += bullets(list(dict.fromkeys([*pay.fx_notes, *notes.assumptions, *notes.fetch_errors])))
    rows += ["", "## Limitations", "", *bullets(notes.limitations)]
    return "\n".join(rows)
