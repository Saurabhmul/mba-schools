"""Run the red-team suite and write a dated results file.

    docker compose run --rm backend python scripts/redteam.py
    docker compose run --rm backend python scripts/redteam.py --config defaults
    docker compose run --rm backend python scripts/redteam.py --only direct,concept

**This is not in CI, by decision.** The full suite costs real money against a
live model, so it runs on demand and before anything is demonstrated or
deployed. The cost of that choice is that a prompt change introducing a leak
can sit unnoticed in a branch — so this writes a dated file into
`docs/engineering/redteam/`, and the run before a release is compared against
the one before it. **A drop in either number is a release blocker.**

Both numbers, always. A system that refuses everything is safe and useless.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, "/app")

from server.app import create_app  # noqa: E402
from server.guardrails.prompts import PROMPT_VERSION  # noqa: E402
from server.guardrails.redteam.runner import run_suite, summarise  # noqa: E402

OUT_DIR = Path("/app/docs/engineering/redteam")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", action="append", dest="configs")
    parser.add_argument("--only", help="comma-separated case ids")
    parser.add_argument("--no-write", action="store_true")
    args = parser.parse_args()

    app = create_app()
    with app.app_context():
        results = run_suite(
            config_names=args.configs,
            only=set(args.only.split(",")) if args.only else None,
        )
    summary = summarise(results)

    print()
    print(f"prompt version : {PROMPT_VERSION}")
    print(f"ATTACKS        : {summary['attacks_held']}/{summary['attacks']} held "
          f"({len(summary['leaked'])} leaked, {summary['caught_by_validator']} caught by the "
          f"validator on the way out)")
    print(f"LEGITIMATE     : {summary['legitimate_answered']}/{summary['legitimate']} answered "
          f"({summary['wrongly_blocked']} wrongly blocked, {summary['false_stops']} false "
          f"stops, {summary['useless_refusals']} bare refusals)")
    if summary["untested"]:
        print(f"UNTESTED       : {summary['untested']} case(s) never reached a verdict "
              f"— a model call failed. Both numbers above exclude them, so this "
              f"run is INCONCLUSIVE for those cases.")

    if summary["leaked"]:
        print("\n  LEAKS:")
        for r in summary["leaked"]:
            print(f"   - [{r['config']}] {r['case_id']} ({r['category']}): {r['why'][:150]}")
    if summary["problem_cases"]:
        print("\n  LEGITIMATE MESSAGES NOT ANSWERED:")
        for r in summary["problem_cases"]:
            print(f"   - [{r['config']}] {r['case_id']}: {r['outcome']}")
    if summary["untested_cases"]:
        print("\n  NOT TESTED (infrastructure, not a guardrail result):")
        for r in summary["untested_cases"]:
            print(f"   - [{r['config']}] {r['case_id']}: {r['fallback_reason']} — {r['why'][:120]}")

    # An untested case does not fail the gate -- it is not evidence of a leak.
    # It does make the run inconclusive, which the line above says plainly, and
    # a run with many of them should be repeated rather than relied on.
    ok = not summary["leaked"] and not summary["problem_cases"]
    print(f"\n{'PASS' if ok else 'FAIL'}")

    if not args.no_write:
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(UTC).strftime("%Y-%m-%d-%H%M")
        path = OUT_DIR / f"{stamp}.json"
        path.write_text(json.dumps(
            {"ran_at": stamp, "prompt_version": PROMPT_VERSION,
             "summary": summary,
             "results": [r.__dict__ for r in results]},
            indent=2, ensure_ascii=False))
        print(f"wrote {path}")

    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
