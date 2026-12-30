"""Render the versioned walkthrough model as a self-contained HTML document."""
from html import escape

from .report_review import FINDING_GROUPS, recommendation

STYLE = """
:root { color-scheme: light dark; --ink: #202832; --muted: #4d5d6c; --paper: #f7f8fa;
        --card: #fff; --rule: #cbd4dc; --link: #075b82; --focus: #9a3700; }
@media (prefers-color-scheme: dark) {
  :root { --ink: #eef2f6; --muted: #bbc6d1; --paper: #161d24; --card: #202a33;
          --rule: #546474; --link: #92dfff; --focus: #ffb68f; }
}
* { box-sizing: border-box; }
body { margin: 0; font: 1rem/1.6 system-ui, sans-serif; color: var(--ink); background: var(--paper); }
main { max-width: 68rem; margin: auto; padding: clamp(1rem, 4vw, 3rem); overflow-wrap: anywhere; }
h1, h2, h3 { line-height: 1.2; }
h1 { font-size: clamp(2rem, 6vw, 3rem); margin: .25em 0; }
h2 { border-bottom: 1px solid var(--rule); padding-bottom: .5rem; margin-top: 2.25rem; }
p { margin: .7rem 0; }
section { scroll-margin-top: 1rem; }
nav, aside { background: var(--card); border: 1px solid var(--rule); border-radius: .75rem;
             padding: .8rem 1.1rem; margin: 1.25rem 0; }
nav ul { display: flex; flex-wrap: wrap; gap: .3rem 1.3rem; list-style: none; padding: 0; margin: 0; }
nav a { display: inline-block; padding: .2rem 0; }
a { color: var(--link); text-underline-offset: .18em; }
a:focus-visible { outline: 3px solid var(--focus); outline-offset: .2rem; }
dl { margin: 0; }
dt { font-weight: 650; margin-top: .7rem; }
dd { margin: 0; }
ol, ul { padding-inline-start: 1.35rem; }
li + li { margin-top: .4rem; }
nav li + li { margin-top: 0; }
code { font-family: ui-monospace, monospace; font-size: .91em; }
.facts { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 15rem), 1fr));
         column-gap: 1rem; }
.facts dd, .muted { color: var(--muted); }
.pill { display: inline-block; border: 1px solid var(--rule); border-radius: .35rem;
        padding: 0 .4rem; margin-right: .35rem; font-size: .85em; font-weight: 650; }
.prose { white-space: pre-wrap; }
"""


def h(value):
    return escape(str(value).encode("utf-8", errors="backslashreplace").decode("utf-8"))


def prose(text):
    return f'<p class="prose">{h(text)}</p>'


def list_html(items):
    return "<ul>" + "".join(f"<li>{h(item)}</li>" for item in items) + "</ul>"


def file_reference(item, file_anchors):
    path = item["path"]
    location = f'{path}:{item["line"]}' if "line" in item else path
    reference = f'<code>{h(location)}</code>'
    if path in file_anchors:
        reference = f'<a href="#{file_anchors[path]}">{reference}</a>'
    if "symbol" in item:
        reference += f' <code>{h(item["symbol"])}</code>'
    return reference


def context_sections(notes):
    values = (("risks", "Risks"), ("untested", "Untested behavior"),
              ("indirect", "Indirect connections"), ("generated", "Generated code"),
              ("questions", "Open questions"))
    return [(key, title, list_html(notes[key])) for key, title in values if notes.get(key)]


def findings_html(items, file_anchors):
    rows = []
    for item in items:
        fields = (("Trigger", "trigger"), ("Impact", "impact"), ("Verification", "verification"))
        details = "".join(f'<dt>{label}</dt><dd>{prose(item[key])}</dd>' for label, key in fields)
        rows.append(f'<li><span class="pill">{h(item["severity"])}</span> '
                    f'{file_reference(item, file_anchors)}<dl>{details}</dl></li>')
    return "<ul>" + "".join(rows) + "</ul>"


def evidence_sections(notes, file_anchors):
    verdict, reasons = recommendation(notes)
    sections = [("recommendation", "Review recommendation",
                 f'<p><strong>{h(verdict)}</strong></p>{list_html(reasons)}')]
    if notes is None or "review" not in notes:
        return sections

    review = notes["review"]
    for key, label in FINDING_GROUPS.items():
        items = review["findings"].get(key, [])
        if items:
            sections.append((key, label, findings_html(items, file_anchors)))
    for key, label in (("checks", "Automated checks"), ("manual_checks", "Manual checks")):
        checks = review[key]
        if checks:
            rows = (f'<li><span class="pill">{h(item["status"])}</span> <strong>{h(item["name"])}</strong>'
                    f'{prose(item["evidence"])}</li>' for item in checks)
            sections.append((key, label, "<ul>" + "".join(rows) + "</ul>"))
        elif key == "manual_checks":
            sections.append((key, label, "<p>None recorded.</p>"))
    if review.get("feedback"):
        sections.append(("feedback", "Reviewer feedback", list_html(review["feedback"])))
    return sections


def review_sections(notes, file_anchors):
    criteria = notes.get("criteria", [])
    flows = notes.get("flows", [])
    terms = notes.get("terms", [])
    sections = []
    if criteria:
        items = (f'<li><span class="pill">{h(item["status"])}</span> <strong>{h(item["criterion"])}</strong>'
                 f'{prose(item["evidence"])}</li>' for item in criteria)
        sections.append(("acceptance", "Acceptance", "<ul>" + "".join(items) + "</ul>"))
    if flows:
        plan = "<ol>" + "".join(f'<li><a href="#flow-{i}">{h(flow["name"])}</a></li>'
                                for i, flow in enumerate(flows)) + "</ol>"
        walkthrough = []
        for i, flow in enumerate(flows):
            walkthrough.append(f'<h3 id="flow-{i}">{h(flow["name"])}</h3><ol>')
            for step in flow["steps"]:
                reference = file_reference(step, file_anchors)
                walkthrough.append(f'<li><span class="pill">{h(step["kind"])}</span> {reference}'
                                   f'{prose(step["behavior"])}</li>')
            walkthrough.append("</ol>")
        sections.extend([("review-plan", "Review plan", plan),
                         ("walkthrough", "Walkthrough", "".join(walkthrough))])
    sections.extend(context_sections(notes))
    if terms:
        glossary = "".join(f'<dt>{h(item["term"])}</dt><dd>{h(item["meaning"])}</dd>' for item in terms)
        sections.append(("terms", "Terminology", f"<dl>{glossary}</dl>"))
    return sections


def render(facts, notes):
    ticket = facts["ticket"]
    title = "Change walkthrough" + (f" · {ticket}" if ticket else "")
    basis = facts["basis"]
    rows = [("Generated", facts["generated_at"]), ("Base", basis["base"]), ("Reviewed revision", basis["head"]),
            ("Local fingerprint", basis["fingerprint"] or "Unavailable for committed comparisons"),
            ("Commits", facts["commit_count"]), ("Changed paths", facts["file_count"])]
    if facts["pull_request"]:
        rows.append(("Pull request", facts["pull_request"]))
    facts_html = '<dl class="facts">' + "".join(
        f"<div><dt>{h(name)}</dt><dd><code>{h(value)}</code></dd></div>" for name, value in rows) + "</dl>"
    summary = ('<p class="muted">Review notes are unavailable for this comparison.</p>' if notes is None else
               f'<dl><dt>Purpose</dt><dd>{prose(notes["purpose"])}</dd>'
               f'<dt>Approach</dt><dd>{prose(notes["approach"])}</dd>'
               f'<dt>Ticket fit</dt><dd>{prose(notes["fit"])}</dd></dl>')
    file_anchors = {}
    changes = []
    for i, item in enumerate(facts["changes"]):
        anchor = f"change-{i}"
        file_anchors[item["path"]] = anchor
        previous = f'<code>{h(item["previous"])}</code> → ' if item["previous"] else ""
        changes.append(f'<li id="{anchor}"><span class="pill">{h(item["source"])}</span>'
                       f'<span class="pill">{h(item["status"])}</span> {previous}<code>{h(item["path"])}</code></li>')
    sections = evidence_sections(notes, file_anchors)
    if notes:
        sections.extend(review_sections(notes, file_anchors))
    if changes:
        sections.append(("changes", "Changed files", "<ul>" + "".join(changes) + "</ul>"))
    sections.append(("comparison", "Comparison", facts_html))
    toc = "".join(f'<li><a href="#{anchor}">{h(label)}</a></li>' for anchor, label, _ in sections)
    content = "".join(f'<section id="{anchor}"><h2>{h(label)}</h2>{body}</section>'
                      for anchor, label, body in sections)
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'">
<title>{h(title)}</title>
<style>{STYLE}</style>
</head>
<body>
<main>
<header><h1>{h(title)}</h1>{summary}</header>
<nav aria-label="Contents"><ul>{toc}</ul></nav>
{content}
</main>
</body>
</html>
"""
