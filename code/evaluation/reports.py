"""Immutable, run-specific independent verdict and accounting reports."""

from collections import Counter
from dataclasses import asdict

from .artifacts import canonical


def summarize(verdicts, faults, split, run_id):
    statuses = Counter(item.verdict for item in verdicts)
    dispositions = Counter(item.disposition for item in verdicts)
    observed = Counter(item.observed_decision or "missing_or_failure" for item in verdicts)
    failed_checks = Counter()
    review_checks = Counter()
    dimensions = Counter()
    for item in verdicts:
        failed_checks.update({check.code for check in item.findings if check.level == "FAIL"})
        review_checks.update({check.code for check in item.findings if check.level == "REVIEW"})
        dimensions.update({check.dimension for check in item.findings if check.level == "FAIL"})
    return {
        "schema_version": "m9-1", "split": split, "run_id": run_id, "cases": len(verdicts),
        "verdicts": {name: statuses[name] for name in ("PASS", "FAIL", "REVIEW")},
        "dispositions": dispositions, "producer_decisions": observed, "failed_dimensions_by_case": dimensions,
        "failed_check_codes_by_case": failed_checks, "review_codes_by_case": review_checks,
        "run_findings": list(faults),
    }


def _line(value):
    return str(value).replace("\r", " ").replace("\n", " ").replace("|", "\\|")


def _verdict_markdown(verdicts, summary):
    sections = [
        "# Independent evaluation", "",
        f"Run **{_line(summary['run_id'])}** · split **{_line(summary['split'])}**",
        "",
        f"Cases {summary['cases']} · PASS {summary['verdicts']['PASS']} · "
        f"FAIL {summary['verdicts']['FAIL']} · REVIEW {summary['verdicts']['REVIEW']}", "",
    ]
    if summary["run_findings"]:
        sections.extend(("## Run findings", "", *(f"- {_line(item)}" for item in summary["run_findings"]), ""))
    for verdict in verdicts:
        sections.extend((f"## {_line(verdict.case_id)} · {verdict.verdict}", "",
                         f"Independent disposition `{verdict.disposition}` · producing decision "
                         f"`{_line(verdict.observed_decision or 'unavailable')}`", ""))
        for finding in verdict.findings:
            sources = " · Sources " + ", ".join(map(_line, finding.source_ids)) if finding.source_ids else ""
            sections.append(f"- **{finding.level}** · {finding.dimension} · `{finding.code}` · "
                            f"{_line(finding.detail)}{sources}")
        sections.append("")
    return "\n".join(sections)


def _usage_markdown(usage, summary):
    count = summary["cases"]
    calls = usage.get("calls", 0)
    tokens = usage.get("total_tokens", 0)
    est = usage.get("estimated_usd", 0)
    billed = usage.get("billed_usd", 0)
    lines = [
        "# Model usage and cost", "",
        f"Run **{_line(summary['run_id'])}** · split **{_line(summary['split'])}** · {count} requests", "",
        f"- Provider calls {calls}",
        f"- Known input tokens {usage.get('input_tokens', 0)}",
        f"- Known output tokens {usage.get('output_tokens', 0)}",
        f"- Known total tokens {tokens}",
        f"- Known cached input tokens {usage.get('cached_tokens', 0)}",
        f"- Known estimated API cost USD {est}",
        f"- Known provider-reported charges USD {billed}",
    ]
    if count:
        from decimal import Decimal

        lines += [
            f"- Known total tokens per request {Decimal(tokens) / count:.6f}",
            f"- Known estimated USD per request {Decimal(est) / count:.8f}",
        ]
    if usage.get("models"):
        lines.extend(("", "| Provider/model | Calls | Input | Output | Total | Estimated USD | Billed USD |",
                      "| --- | ---: | ---: | ---: | ---: | ---: | ---: |"))
        for label, values in sorted(usage["models"].items()):
            lines.append(f"| {_line(label)} | {values['calls']} | {values['input_tokens']} | {values['output_tokens']} | "
                         f"{values['total_tokens']} | {values['estimated_usd']} | {values['billed_usd']} |")
    unknown = {name: value for name, value in usage.items() if name.startswith("unknown_")}
    if unknown:
        lines.extend(("", "Unknown fields by receipt", "", *(f"- {key} {val}" for key, val in sorted(unknown.items()))))
    if usage.get("findings"):
        lines.extend(("", "Usage findings", "", *(f"- {code}" for code in usage["findings"])))
    return "\n".join(lines) + "\n"


def write_reports(directory, verdicts, summary, usage):
    directory.mkdir(parents=True, exist_ok=True)
    if any(directory.iterdir()):
        raise ValueError("report destination must be fresh or empty")
    content = {
        "verdicts.jsonl": "".join(canonical(asdict(verdict)) + "\n" for verdict in verdicts),
        "evaluation.md": _verdict_markdown(verdicts, summary),
        "usage_report.md": _usage_markdown(usage, summary),
        "summary.json": canonical(summary) + "\n",
    }
    for name, data in content.items():
        with (directory / name).open("x", encoding="utf-8", newline="\n") as stream:
            stream.write(data)
