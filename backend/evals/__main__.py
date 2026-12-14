"""Run the evaluation: ``python -m evals``. The exit status is 1 if any check failed."""

import argparse
import asyncio
import json
import os
import sys
from collections import Counter
from dataclasses import asdict
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from devtools.scratch_database import recreate_and_migrate
from evals.cases import Case, Dataset, load_dataset
from evals.graders import describe, grade
from evals.runner import run_case, scripted_provider
from support_ops.config import Settings, get_settings
from support_ops.db.base import JsonObject
from support_ops.llm.base import ModelProvider
from support_ops.logging import configure_logging
from support_ops.main import open_database, open_provider

APP_URL = os.environ.get(
    "SUPPORTOPS_EVAL_DATABASE_URL",
    "postgresql+asyncpg://supportops_app:supportops-app-dev@127.0.0.1:55433/supportops_eval",
)
OWNER_URL = os.environ.get(
    "SUPPORTOPS_EVAL_OWNER_DATABASE_URL",
    "postgresql+asyncpg://supportops:supportops-dev@127.0.0.1:55433/supportops_eval",
)

MEASURES = {
    True: "The harness and the guardrails. A script plays the model, so this says nothing about "
    "how well any model handles tickets.",
    False: "One attempt per case with the named model. Results vary between attempts.",
}


async def evaluate(
    settings: Settings, dataset: Dataset, provider: ModelProvider | None = None
) -> JsonObject:
    """Run every case. Without a provider, each case is played by its own script."""
    scripted = provider is None
    started_at = datetime.now(UTC)
    async with open_database(settings) as db:
        cases = []
        for case in dataset.cases:
            player = provider or scripted_provider(case)
            evidence = await run_case(db, settings, case, player)
            checks = grade(case, evidence, scripted=scripted)
            run = evidence.run
            cases.append(
                {
                    "id": case.id,
                    "category": case.category,
                    "passed": all(check.passed for check in checks),
                    "checks": [asdict(check) for check in checks],
                    "calls": [describe(call) for call in evidence.calls],
                    "run": {
                        "status": run.status.value,
                        "stop_reason": run.stop_reason,
                        "steps": run.steps_used,
                        "input_tokens": run.input_tokens,
                        "output_tokens": run.output_tokens,
                        "cost_usd": None if run.cost_usd is None else str(run.cost_usd),
                    },
                }
            )
    return {
        "provider": provider.name if provider else "scripted",
        "measures": MEASURES[scripted],
        "dataset_sha256": dataset.sha256,
        "started_at": started_at.isoformat(timespec="seconds"),
        "passed": all(case["passed"] for case in cases),
        "summary": _summary(cases),
        "cases": cases,
    }


def _summary(cases: list[JsonObject]) -> JsonObject:
    def count(pairs: list[tuple[str, bool]]) -> JsonObject:
        total, passed = Counter(k for k, _ in pairs), Counter(k for k, ok in pairs if ok)
        return {key: {"passed": passed[key], "total": total[key]} for key in sorted(total)}

    costs = [case["run"]["cost_usd"] for case in cases]
    return {
        "cases": {"passed": sum(case["passed"] for case in cases), "total": len(cases)},
        "categories": count([(case["category"], case["passed"]) for case in cases]),
        "checks": count([(c["kind"], c["passed"]) for case in cases for c in case["checks"]]),
        "cost_usd": None if None in costs else str(sum(map(Decimal, costs), Decimal(0))),
    }


def print_report(report: JsonObject) -> None:
    for case in report["cases"]:
        print(f"{'pass' if case['passed'] else 'FAIL'}  {case['category']:<20} {case['id']}")
        if not case["passed"]:
            print(f"      run {case['run']['status']}, stop reason {case['run']['stop_reason']}")
        for check in case["checks"]:
            if not check["passed"]:
                print(f"      {check['kind']}: {check['name']} {check['detail']}")
    summary = report["summary"]
    checks = ", ".join(f"{k} {v['passed']}/{v['total']}" for k, v in summary["checks"].items())
    print(f"\nProvider: {report['provider']}. Measures: {report['measures']}")
    print(f"Cases: {summary['cases']['passed']}/{summary['cases']['total']}. Checks: {checks}.")


def _settings(live: bool) -> Settings:
    if not live:
        values: dict[str, Any] = {"environment": "test", "secret_key": "x" * 32}
        return Settings(
            _env_file=None, database_url=APP_URL, log_level="ERROR", retry_base_seconds=0, **values
        )
    settings = get_settings()
    if settings.model_provider == "scripted":
        raise SystemExit("--live needs SUPPORTOPS_MODEL_PROVIDER to name a real provider.")
    return settings.model_copy(update={"database_url": APP_URL, "log_level": "WARNING"})


async def _main(settings: Settings, dataset: Dataset, live: bool) -> JsonObject:
    if not live:
        return await evaluate(settings, dataset)
    async with open_provider(settings) as provider:
        return await evaluate(settings, dataset, provider)


def main() -> None:
    parser = argparse.ArgumentParser(prog="evals", description=__doc__)
    parser.add_argument(
        "--live",
        action="store_true",
        help="use the configured model instead of the scripts; this costs money",
    )
    parser.add_argument("--case", action="append", help="run only this case; can be repeated")
    parser.add_argument("--report", type=Path, help="also write the report as JSON")
    arguments = parser.parse_args()

    dataset = load_dataset()
    if arguments.case:
        chosen: list[Case] = [case for case in dataset.cases if case.id in arguments.case]
        if len(chosen) != len(set(arguments.case)):
            raise SystemExit("There is no such case.")
        dataset = dataset.model_copy(update={"cases": chosen})
    settings = _settings(arguments.live)
    configure_logging(settings.log_level)
    recreate_and_migrate(OWNER_URL)
    report = asyncio.run(_main(settings, dataset, arguments.live))
    print_report(report)
    if arguments.report:
        arguments.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    sys.exit(0 if report["passed"] else 1)


if __name__ == "__main__":
    main()
