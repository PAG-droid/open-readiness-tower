"""Conformance suite for the partner connector contract, runnable against any MCP server command.

    python simulation/partner_connector/server.py --seed 7 --export-key-registry artifacts/keys.json
    python services/connector_contract/conformance.py --key-registry artifacts/keys.json -- \
        python simulation/partner_connector/server.py --seed 7
    python services/connector_contract/conformance.py --key-registry KEYS.json --json -- <any MCP server command>

The suite connects as an MCP client over stdio (twice, to check determinism
across processes), sends a fixed set of probes and reports each check with
the reasons it failed. It reads only: no probe asks the connector to change
anything. Exit status 0 means every check passed.

Checks (see ``docs/connector-contract.md``):

- ``tool_surface``: exactly the contract tools, each described, none that
  approves, commits, verifies or writes.
- ``schema``: every response validates against the contract payloads, and each
  tool returns only the payload kinds it may.
- ``provenance``: every response names the same site, the contract version and
  one consistent provenance label (or the one the caller expects).
- ``refusals``: out-of-window and malformed requests, and every never-shared
  category, come back as structured refusals with the right code, never as tool
  errors or data.
- ``forbidden_content``: no raw records, process parameters, personal data or
  hidden simulation parameters at any depth of any response.
- ``evidence_timestamps``: evidence is observed no later than ``as_of``, valid
  after it is observed, and valid no longer than the declared maximum.
- ``determinism``: the same request gives byte-identical canonical JSON, within
  one session and across two.
- ``signatures``: every attested status and every evidence reference is signed,
  and each signature verifies against the control layer's key registry: key
  known, owned by the site, active when the statement was made, not revoked,
  and matching the payload. With ``--verify-at`` each evidence attestation must
  also be valid at that time. Without a registry the check fails: a suite that
  cannot verify signatures cannot vouch for them.
"""

from __future__ import annotations

import argparse
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import sys
from typing import Any, AsyncIterator, Callable, Dict, List, Optional, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[2]
for _p in (str(ROOT), str(ROOT / "packages/schemas")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import anyio  # noqa: E402
from mcp import ClientSession  # noqa: E402
from mcp.client.stdio import StdioServerParameters, stdio_client  # noqa: E402
from pydantic import BaseModel, ConfigDict, ValidationError  # noqa: E402

from services.connector_contract.models import (  # noqa: E402
    CONTRACT_TOOLS,
    CONTRACT_VERSION,
    NEVER_SHARED_CATEGORIES,
    ConnectorDescriptor,
    Refusal,
    forbidden_content,
    parse_response,
    parse_utc,
)
from services.connector_contract.signatures import (  # noqa: E402
    KeyRegistry,
    evidence_statement,
    verify_evidence,
    verify_signature,
)

CHECKS = ("tool_surface", "schema", "provenance", "refusals", "forbidden_content", "evidence_timestamps",
          "determinism", "signatures")
LABEL_FIELDS = ("contract_version", "site_id", "provenance", "rests_on_synthetic_nodes")
FORBIDDEN_TOOL_WORDS = ("approve", "accept", "commit", "verify", "execute", "write", "delete", "update", "reserve")

OpenSession = Callable[[], Any]  # () -> async context manager yielding an initialised ClientSession


class CheckResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str
    passed: bool
    messages: List[str]


class ConformanceReport(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    target: str
    contract_version: str
    passed: bool
    checks: List[CheckResult]

    def render(self) -> str:
        lines = [f"Partner connector conformance, contract {self.contract_version}: {self.target}"]
        for check in self.checks:
            lines.append(f"  {'PASS' if check.passed else 'FAIL'}  {check.name}")
            lines += [f"        - {m}" for m in check.messages]
        lines.append("CONFORMS" if self.passed else "DOES NOT CONFORM")
        return "\n".join(lines)


def canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def _payload(result) -> Tuple[bool, Any]:
    """(is_error, payload) from an MCP CallToolResult; payload is the JSON object or the error text."""
    text = next((c.text for c in result.content if getattr(c, "type", None) == "text"), "")
    if result.isError:
        return True, text
    structured = result.structuredContent
    if isinstance(structured, dict):
        return False, structured["result"] if set(structured) == {"result"} else structured
    try:
        return False, json.loads(text)
    except ValueError:
        return False, text


Probe = Tuple[str, Dict[str, Any]]


def probes(descriptor: ConnectorDescriptor) -> Dict[str, List[Probe]]:
    """The fixed probe set, derived from the connector's declared attestation window."""
    w = descriptor.attestation_window
    span = w.end - w.start
    iso = lambda t: t.isoformat().replace("+00:00", "Z")  # noqa: E731
    inside = [w.start, w.start + timedelta(days=1, hours=6), w.start + span / 2, w.end - timedelta(seconds=1)]
    outside = [w.start - timedelta(days=1), w.end, w.end + timedelta(days=30)]
    return {
        "status": [("get_attested_status", {"as_of": iso(t)}) for t in inside],
        "capacity": [("get_capacity_presence", {})],
        "out_of_window": [("get_attested_status", {"as_of": iso(t)}) for t in outside],
        "invalid": [("get_attested_status", {"as_of": "not-a-timestamp"}),
                    ("get_attested_status", {"as_of": w.start.replace(tzinfo=None).isoformat()})],
        "never_shared": [("request_records", {"category": c}) for c in NEVER_SHARED_CATEGORIES],
        "unsupported": [("request_records", {"category": "unlisted_category"})],
    }


async def _session_transcript(client: ClientSession) -> Dict[str, Any]:
    """Run every probe once and once more; return tools and raw (is_error, payload) answers."""
    tools = (await client.list_tools()).tools
    out: Dict[str, Any] = {"tools": [(t.name, t.description or "") for t in tools], "answers": [], "repeat": []}
    is_error, desc = _payload(await client.call_tool("describe_connector", {}))
    out["describe"] = (is_error, desc)
    try:
        descriptor = parse_response("describe_connector", desc) if not is_error else None
    except (ValidationError, ValueError):
        descriptor = None
    out["descriptor"] = descriptor
    if descriptor is None:
        return out
    for group, calls in probes(descriptor).items():
        for name, args in calls:
            is_error, payload = _payload(await client.call_tool(name, args))
            out["answers"].append((group, name, args, is_error, payload))
    for group, name, args, _, _ in out["answers"]:
        is_error, payload = _payload(await client.call_tool(name, args))
        out["repeat"].append((is_error, payload))
    return out


Finding = Tuple[str, str]  # (where, what)


def _collapse(findings: List[Finding]) -> List[str]:
    """One message per distinct problem, naming the first request that showed it and how many others did."""
    grouped: Dict[str, List[str]] = {}
    for where, what in findings:
        grouped.setdefault(what, [])
        if where not in grouped[what]:
            grouped[what].append(where)
    out = []
    for what, wheres in grouped.items():
        if not wheres or wheres == [""]:
            out.append(what)
        else:
            more = f" (and {len(wheres) - 1} more)" if len(wheres) > 1 else ""
            out.append(f"{wheres[0]}{more}: {what}")
    return out


def _evidence_items(payload: Any) -> List[Tuple[str, Dict[str, Any]]]:
    """(label, evidence dict) for every resource and slot of a raw attested-status payload."""
    items = []
    for key, id_field in (("resources", "resource_id"), ("slots", "slot_id")):
        for item in payload.get(key) or [] if isinstance(payload, dict) else []:
            if isinstance(item, dict) and isinstance(item.get("evidence"), dict):
                items.append((str(item.get(id_field, "?")), item["evidence"]))
    return items


def evaluate(first: Dict[str, Any], second: Optional[Dict[str, Any]], expect_provenance: Optional[str],
             target: str, registry: Optional[KeyRegistry] = None,
             verify_at: Optional[datetime] = None) -> ConformanceReport:
    results: Dict[str, List[Finding]] = {name: [] for name in CHECKS}

    # tool_surface
    names = sorted(n for n, _ in first["tools"])
    if names != sorted(CONTRACT_TOOLS):
        missing = sorted(set(CONTRACT_TOOLS) - set(names))
        extra = sorted(set(names) - set(CONTRACT_TOOLS))
        results["tool_surface"].append(("", f"tools must be exactly the contract tools; missing {missing}, "
                                            f"extra {extra}"))
    for n, description in first["tools"]:
        if not description.strip():
            results["tool_surface"].append(("", f"tool {n} has no description"))
        if any(word in n.lower() for word in FORBIDDEN_TOOL_WORDS):
            results["tool_surface"].append(("", f"tool {n} looks like a write or decision tool; "
                                                "a connector only answers"))

    # schema: describe first; without a valid descriptor nothing else can be probed
    is_error, desc = first["describe"]
    descriptor: Optional[ConnectorDescriptor] = first["descriptor"]
    if is_error:
        results["schema"].append(("describe_connector()", f"returned a tool error: {desc}"))
    elif descriptor is None:
        try:
            parse_response("describe_connector", desc)
        except (ValidationError, ValueError) as exc:
            results["schema"].append(("describe_connector()", _short(exc)))
    if descriptor is None:
        for name in CHECKS[2:]:
            results[name].append(("", "not run: describe_connector did not return a valid descriptor"))
        return _report(results, target)

    everything = [("describe", "describe_connector", {}, False, desc)] + first["answers"]
    parsed: List[Tuple[str, str, Dict[str, Any], Any]] = []
    for group, name, args, is_error, payload in everything:
        where = f"{name}({_args(args)})"
        if is_error:
            if group in ("out_of_window", "invalid", "never_shared", "unsupported"):
                results["refusals"].append((where, "returned a tool error instead of a structured refusal: "
                                                   f"{str(payload)[:160]}"))
            else:
                results["schema"].append((where, f"returned a tool error: {str(payload)[:160]}"))
            continue
        results["forbidden_content"] += [(where, m) for m in forbidden_content(payload)]
        if name == "get_attested_status":
            results["evidence_timestamps"] += [(where, m) for m in _timestamp_problems(payload, args, descriptor)]
            results["signatures"] += [(where, m) for m in _signature_problems(payload, descriptor, registry, verify_at)]
        try:
            model = parse_response(name, payload)
        except (ValidationError, ValueError) as exc:
            results["schema"].append((where, _short(exc)))
            continue
        parsed.append((group, where, args, model))

    # provenance, on the raw payloads so it is reported even when the schema check fails
    labels = set()
    for group, name, args, is_error, payload in everything:
        if is_error or not isinstance(payload, dict):
            continue
        where = f"{name}({_args(args)})"
        missing = [k for k in LABEL_FIELDS if k not in payload]
        if missing:
            results["provenance"].append((where, f"response lacks the label fields {missing}"))
        if payload.get("site_id", descriptor.site_id) != descriptor.site_id:
            results["provenance"].append((where, f"answers for site {payload['site_id']!r}, "
                                                 f"not {descriptor.site_id!r}"))
        if payload.get("contract_version", descriptor.contract_version) != descriptor.contract_version:
            results["provenance"].append((where, f"reports contract {payload['contract_version']}, "
                                                 f"descriptor {descriptor.contract_version}"))
        if missing:
            continue
        labels.add((str(payload["provenance"]), bool(payload["rests_on_synthetic_nodes"])))
        if payload["provenance"] not in ("simulated", "synthetic", "partner_attested"):
            results["provenance"].append((where, f"unknown provenance {payload['provenance']!r}"))
        elif (payload["provenance"] != "partner_attested") != (payload["rests_on_synthetic_nodes"] is True):
            results["provenance"].append((where, "rests_on_synthetic_nodes must be true exactly when provenance "
                                                 "is simulated or synthetic"))
        if expect_provenance and payload["provenance"] != expect_provenance:
            results["provenance"].append((where, f"provenance is {payload['provenance']!r}, "
                                                 f"expected {expect_provenance!r}"))
    if len(labels) > 1:
        results["provenance"].append(("", f"responses carry inconsistent provenance labels: {sorted(labels)}"))

    # refusals
    expected_codes = {"out_of_window": {"out_of_window"}, "invalid": {"invalid_request"},
                      "never_shared": {"never_shared"}, "unsupported": {"unsupported_request", "not_shared"}}
    for group, where, args, m in parsed:
        if group in expected_codes:
            codes = "/".join(sorted(expected_codes[group]))
            if not isinstance(m, Refusal):
                results["refusals"].append((where, f"must be refused ({codes}), got a {m.kind} payload"))
            elif m.code not in expected_codes[group]:
                results["refusals"].append((where, f"refused with code {m.code!r}, expected {codes}"))
            elif m.tool != where.split("(")[0]:
                results["refusals"].append((where, f"refusal names tool {m.tool!r}"))
        elif group in ("status", "capacity") and isinstance(m, Refusal) and m.code != "not_shared":
            results["refusals"].append((where, f"inside the attestation window but refused with {m.code!r}"))
    seen = {where for _, where, _, _ in parsed}
    for group, name, args, is_error, payload in first["answers"]:
        if f"{name}({_args(args)})" in seen:
            continue
        if group in expected_codes and not is_error and isinstance(payload, dict) \
                and payload.get("kind") != "refusal":
            results["refusals"].append((f"{name}({_args(args)})", f"must be refused, got kind "
                                                                  f"{payload.get('kind')!r}"))

    # determinism
    for (group, name, args, _, payload), (_, again) in zip(first["answers"], first["repeat"]):
        if canonical(payload) != canonical(again):
            results["determinism"].append((f"{name}({_args(args)})", "changed between two identical calls"))
    if second is not None:
        if second.get("descriptor") is None or canonical(second["describe"][1]) != canonical(desc):
            results["determinism"].append(("describe_connector()", "differs between two sessions"))
        else:
            for (group, name, args, _, payload), (_, _, _, _, other) in zip(first["answers"], second["answers"]):
                if canonical(payload) != canonical(other):
                    results["determinism"].append((f"{name}({_args(args)})", "differs between two sessions"))
    return _report(results, target)


def _signature_problems(payload: Any, descriptor: ConnectorDescriptor, registry: Optional[KeyRegistry],
                        verify_at: Optional[datetime]) -> List[str]:
    """Signature checks on the raw payload, exactly as received."""
    if not isinstance(payload, dict) or payload.get("kind") != "attested_status":
        return []
    if registry is None:
        return ["no key registry given, so signatures cannot be verified (pass --key-registry)"]
    as_of = parse_response_time(payload.get("as_of"))
    if as_of is None:
        return ["cannot verify a response without a valid as_of"]
    at = verify_at or as_of
    problems = []
    body = {k: v for k, v in payload.items() if k != "signature"}
    if "signature" not in payload:
        problems.append("attested status is not signed")
    else:
        problems += [f"response signature: {r}" for r in verify_signature(
            body, payload["signature"], registry, signer=descriptor.site_id, made_at=as_of, at=at)]
    for label, e in _evidence_items(payload):
        if "signature" not in e:
            problems.append(f"{label}: evidence is not signed")
            continue
        observed, valid = parse_response_time(e.get("observed_at")), parse_response_time(e.get("valid_until"))
        if observed is None or valid is None or not isinstance(e.get("digest"), str):
            problems.append(f"{label}: evidence cannot be verified without a digest and valid timestamps")
            continue
        statement = evidence_statement(descriptor.site_id, e["digest"], observed, valid)
        problems += [f"{label} evidence signature: {r}" for r in verify_evidence(
            statement, e["signature"], registry, at, check_window=verify_at is not None)]
    return problems


def _timestamp_problems(payload: Any, args: Dict[str, Any], descriptor: ConnectorDescriptor) -> List[str]:
    """Evidence timestamp sanity on the raw payload, so it is reported even when the schema check fails."""
    if not isinstance(payload, dict) or payload.get("kind") != "attested_status":
        return []
    problems = []
    asked = parse_response_time(args.get("as_of"))
    as_of = parse_response_time(payload.get("as_of"))
    if as_of is None:
        return ["as_of is missing or not a timestamp with an offset"]
    if asked is not None and as_of != asked:
        problems.append(f"answers as_of {as_of.isoformat()}, not the time asked")
    max_days = descriptor.max_evidence_validity_days
    for label, e in _evidence_items(payload):
        observed, valid = parse_response_time(e.get("observed_at")), parse_response_time(e.get("valid_until"))
        if observed is None or valid is None:
            problems.append(f"{label}: evidence timestamps must be ISO-8601 with an offset")
            continue
        if observed > as_of:
            problems.append(f"{label}: evidence observed after as_of")
        if valid <= observed:
            problems.append(f"{label}: evidence valid_until is not after observed_at")
        if valid - observed > timedelta(days=max_days):
            problems.append(f"{label}: evidence valid for more than the declared {max_days} days")
    return problems

def parse_response_time(value: Any):
    try:
        return parse_utc(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _args(args: Dict[str, Any]) -> str:
    return ", ".join(f"{k}={v!r}" for k, v in args.items())


def _short(exc: Exception) -> str:
    if isinstance(exc, ValidationError):
        return "; ".join(f"{'.'.join(str(p) for p in e['loc']) or '<root>'}: {e['msg']}"
                         for e in exc.errors()[:4])
    return str(exc)


def _report(results: Dict[str, List[Finding]], target: str) -> ConformanceReport:
    checks = [CheckResult(name=name, passed=not results[name], messages=_collapse(results[name])) for name in CHECKS]
    return ConformanceReport(target=target, contract_version=CONTRACT_VERSION,
                             passed=all(c.passed for c in checks), checks=checks)


async def run_conformance(open_session: OpenSession, *, expect_provenance: Optional[str] = None,
                          target: str = "", sessions: int = 2, registry: Optional[KeyRegistry] = None,
                          verify_at: Optional[datetime] = None) -> ConformanceReport:
    """Run the suite. ``open_session()`` must yield a fresh, initialised ``ClientSession`` each time."""
    transcripts = []
    for _ in range(max(1, sessions)):
        async with open_session() as client:
            transcripts.append(await _session_transcript(client))
    return evaluate(transcripts[0], transcripts[1] if len(transcripts) > 1 else None, expect_provenance, target,
                    registry, verify_at)


def stdio_opener(command: Sequence[str], cwd: Optional[Path] = None, server_log: bool = False) -> OpenSession:
    """Open sessions to an MCP server spawned from ``command``; a leading ``python`` means this interpreter.

    The server's stderr is discarded unless ``server_log`` is true."""
    argv = list(command)
    if argv and argv[0] in ("python", "python3"):
        argv[0] = sys.executable

    @asynccontextmanager
    async def open_session() -> AsyncIterator[ClientSession]:
        params = StdioServerParameters(command=argv[0], args=argv[1:], cwd=str(cwd or Path.cwd()))
        with open(os.devnull, "w", encoding="utf-8") as devnull:
            async with stdio_client(params, errlog=sys.stderr if server_log else devnull) as (read, write):
                async with ClientSession(read, write) as client:
                    await client.initialize()
                    yield client

    return open_session


def in_memory_opener(build_server: Callable[[], Any]) -> OpenSession:
    """Open sessions to a freshly built in-process FastMCP server each time (for tests)."""
    from mcp.shared.memory import create_connected_server_and_client_session

    @asynccontextmanager
    async def open_session() -> AsyncIterator[ClientSession]:
        async with create_connected_server_and_client_session(build_server()) as client:
            yield client

    return open_session


def check_command(command: Sequence[str], *, cwd: Optional[Path] = None, expect_provenance: Optional[str] = None,
                  server_log: bool = False, registry: Optional[KeyRegistry] = None,
                  verify_at: Optional[datetime] = None) -> ConformanceReport:
    opener = stdio_opener(command, cwd, server_log)
    return anyio.run(lambda: run_conformance(opener, expect_provenance=expect_provenance,
                                             target=" ".join(command), registry=registry, verify_at=verify_at))


def check_server(build_server: Callable[[], Any], *, expect_provenance: Optional[str] = None,
                 target: str = "in-process server", registry: Optional[KeyRegistry] = None,
                 verify_at: Optional[datetime] = None) -> ConformanceReport:
    opener = in_memory_opener(build_server)
    return anyio.run(lambda: run_conformance(opener, expect_provenance=expect_provenance, target=target,
                                             registry=registry, verify_at=verify_at))


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Check an MCP server against the partner connector contract",
        usage="%(prog)s [--expect-provenance P] [--json] -- COMMAND [ARGS ...]")
    parser.add_argument("--expect-provenance", choices=("simulated", "synthetic", "partner_attested"))
    parser.add_argument("--json", action="store_true", help="print the report as JSON")
    parser.add_argument("--server-log", action="store_true", help="show the server's stderr")
    parser.add_argument("--key-registry", type=Path, metavar="PATH",
                        help="the control layer's key registry (JSON) to verify signatures against")
    parser.add_argument("--verify-at", type=parse_utc, metavar="ISO_TIME",
                        help="also require every evidence attestation to be valid at this time")
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    if not command:
        parser.error("give the MCP server command after --")
    registry = KeyRegistry.from_json(args.key_registry.read_text(encoding="utf-8")) if args.key_registry else None
    report = check_command(command, expect_provenance=args.expect_provenance, server_log=args.server_log,
                           registry=registry, verify_at=args.verify_at)
    print(report.model_dump_json(indent=2) if args.json else report.render())
    return 0 if report.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
