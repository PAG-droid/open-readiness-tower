"""Rebuild a Monte-Carlo report from the evidence record alone.

    python simulation/monte_carlo/replay.py --ledger artifacts/evidence.sqlite [--run-id ID] [--out report.json]

Reads the run header and replicate rows (all ``provenance: simulated``),
reassembles the report without re-simulating, and checks it against the report
hash recorded at run time. It also verifies the ledger's hash chain. Output is
synthetic and simulated; it authorizes nothing.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys
from typing import Sequence

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "packages/schemas")]

from services.evidence_record.ledger import EvidenceLedger  # noqa: E402
from simulation.monte_carlo import metrics  # noqa: E402
from simulation.monte_carlo.run_mc import replay_report, report_bytes, report_sha256  # noqa: E402


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--ledger", type=Path, required=True)
    parser.add_argument("--run-id", help="run to replay (default: the most recent)")
    parser.add_argument("--out", type=Path, help="write the replayed report.json here")
    args = parser.parse_args(argv)
    if not args.ledger.exists():
        parser.error(f"no evidence record at {args.ledger}")
    with EvidenceLedger(args.ledger) as ledger:
        rows = ledger.verify_chain()
        runs = ledger.rows("run")
        if not runs:
            parser.error("the evidence record holds no runs")
        run_id = args.run_id or runs[-1].record_id
        try:
            report = replay_report(ledger, run_id)
        except ValueError as exc:
            parser.error(str(exc))
    if args.out:
        args.out.write_bytes(report_bytes(report))
    print(metrics.LABEL)
    print(f"  evidence chain intact ({rows} rows); run {run_id} replayed, report sha256 {report_sha256(report)[:16]} matches")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
