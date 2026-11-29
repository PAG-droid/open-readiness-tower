"""Run six synthetic readiness benchmarks and build a standalone visual report."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "packages/schemas")]

from open_readiness_schemas.models import ActionRecord
from open_readiness_schemas.planning import Plan
from services.constraint_solver.readiness import solve_plan

FIXTURES = ROOT / "simulation/fixtures/readiness_benchmark"
TEMPLATE = Path(__file__).with_name("report.html")


def run_suite():
    cases = []
    for path in sorted(FIXTURES.glob("*.json")):
        raw = path.read_bytes()
        case = json.loads(raw)
        checkpoints, proposals = [], {}
        for item in case["checkpoints"]:
            plan = Plan.model_validate(item["plan"])
            result = solve_plan(plan)
            if len(result["allocations"]) != item["expected_allocated"]:
                raise AssertionError(f"{case['case_id']}: allocation count differs from benchmark expectation")
            for requirement in item.get("expected_reasons", []):
                matching = [row for row in result["assessments"] if row["candidate_id"] == requirement["candidate_id"]
                            and row["slot_id"] == requirement["slot_id"]]
                if not matching or not any(reason["code"] == requirement["code"] for reason in matching[0]["reasons"]):
                    raise AssertionError(f"{case['case_id']}: missing expected reason {requirement}")
            created = []
            for unresolved in result["unresolved"]:
                candidate = unresolved["candidate_id"]
                if candidate not in proposals:
                    action = ActionRecord(
                        action_id="review-" + sha256(f"{case['case_id']}:{candidate}".encode()).hexdigest()[:20],
                        domain="MANUFACTURING", title=f"Review unresolved allocation for {candidate}",
                        description="Assess the reported constraints and missing evidence. This synthetic proposal does not authorize a reservation or operation.",
                        assigned_human_owner=plan.human_owner,
                        executing_partner_id="UNASSIGNED_PENDING_HUMAN_REVIEW",
                        created_at=plan.as_of, updated_at=plan.as_of,
                    ).model_dump(mode="json")
                    proposals[candidate] = action
                    created.append({"event": "PROPOSAL_CREATED", "at": plan.as_of.isoformat(), "action_id": action["action_id"]})
            checkpoints.append({"day": item["day"], "description": item["description"],
                                "plan": plan.model_dump(mode="json"), "result": result,
                                "proposals": list(proposals.values()), "audit": created})
        cases.append({"case_id": case["case_id"], "title": case["title"], "question": case["question"],
                      "source": path.relative_to(ROOT).as_posix(), "source_sha256": sha256(raw).hexdigest(),
                      "checkpoints": checkpoints})
    if len(cases) != 6:
        raise AssertionError("Expected exactly six benchmark cases")
    return {"schema_version": 1, "benchmark_version": "0.3.0-demo.1", "synthetic_only": True,
            "reference_horizon_days": 100, "cases": cases}


def render(report):
    # JSON in an inert script element must still escape HTML closing tags.
    data = json.dumps(report, separators=(",", ":"), ensure_ascii=True).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    return TEMPLATE.read_text(encoding="utf-8").replace("__BENCHMARK_JSON__", data)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("artifacts/readiness-benchmark"))
    parser.add_argument("--check-site", type=Path, help="verify committed report matches the current fixtures and solver")
    args = parser.parse_args(argv)
    report = run_suite()
    html = render(report)
    if args.check_site:
        if args.check_site.read_text(encoding="utf-8") != html:
            parser.exit(1, "Committed report is stale. Regenerate the benchmark report.\n")
    else:
        args.output.mkdir(parents=True, exist_ok=True)
        (args.output / "index.html").write_text(html, encoding="utf-8")
        (args.output / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    for case in report["cases"]:
        counts = " -> ".join(str(len(item["result"]["allocations"])) for item in case["checkpoints"])
        print(f"PASS {case['case_id']}: {counts} allocated")
    print("6 synthetic benchmarks passed; no operational authorization or independent proof verification.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
