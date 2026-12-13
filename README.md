# Marketing Allocation Engine

A deterministic-first AI agent and independent trace evaluator for marketing campaign budget allocation across multi-market ad placements, A/B experiments, creative assets, and safety constraints.

## Overview

Given a campaign brief, remaining budget, evidence cutoff (`as_of`), primary optimization objective (`cost_per_outcome`, `net_value`, or `max_confirmed_outcomes`), and a secondary guardrail limit (e.g., maximum uninstall or return rate, or minimum routing share), the engine:

1. **Ingests & Binds Requests** (`code/campaign/requests.py`, `api.py`): Validates request schemas, matches campaign briefs, and extracts literal clauses and constraints.
2. **Retrieves Cutoff-Bound Evidence** (`code/campaign/evidence.py`, `authority.py`, `completion.py`): Queries 8 read-only SQLite databases (`reported_on <= as_of`), resolves revision authority, inspects creative assets (`Pillow` / `PyAV`), and freezes an immutable `InvestigationSnapshot`.
3. **Evaluates Rules & Optimizes Budgets** (`code/campaign/rules.py`, `metrics.py`, `comparisons.py`, `allocation.py`): Computes exact `Fraction` metrics, enforces local/shared/dated caps and secondary limits, and runs an exact integer-cent portfolio optimizer—leaving unsupported spend unallocated.
4. **Explains & Publishes** (`code/campaign/recommendations.py`, `experiments.py`, `trace.py`, `writer.py`, `publication.py`): Composes evidence-linked rationales, A/B comparison findings, and test feasibility checks into UTF-8 LF CSV output and detached `CaseEnvelope` traces with a `RunManifest`.
5. **Independently Audits** (`code/evaluation/`): Reconstructs raw evidence in a separate process without importing planner decision logic, verifies trace/manifest integrity and constraint compliance, and renders `code/evaluation/evaluation.md` and `code/evaluation/usage_report.md`.

## Quick Start

Use CPython 3.12 from the repository root:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r code/requirements.txt
```

Run configuration validation, batch evaluation, and independent audit:

```powershell
.\.venv\Scripts\python.exe -B code/main.py --validate-config
.\.venv\Scripts\python.exe -B code/main.py --run
.\.venv\Scripts\python.exe -B code/evaluation/main.py --split scored --dataset dataset --output output.csv --run-dir code/evaluation/traces --report-dir .runs/reports
```

Run the offline test suite (668 tests):

```powershell
Push-Location code
..\.venv\Scripts\python.exe -B -m pytest -q
Pop-Location
```

For detailed module interfaces, API usage, and configuration options, see [code/README.md](code/README.md).

## Project Structure

- `code/campaign/` — Core decision agent, SQLite evidence reader, creative inspector, rule compiler, exact allocator, trace/CSV writer, and optional disabled-by-default LLM adapter (`inference.py`, `accounting.py`).
- `code/evaluation/` — Independent raw-data replay, verdict engine, and report generator (`evaluation.md`, `usage_report.md`).
- `code/tests/` — Offline unit, oracle, mutation, sample, and evaluator regression suite.
- `dataset/` — Campaign briefs, request splits, SQLite evidence tables, and media assets.
- `codex/` — Architecture, design, decision register, and milestone documentation.
