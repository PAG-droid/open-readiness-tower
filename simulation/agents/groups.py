"""The nine bounded agent groups as deterministic MCP clients (design Part II.3, Part III; plan step 3).

Each group is a small, deterministic worker behind an ``AgentRuntimeManifest``
(``simulation/fixtures/agents/groups.json``): a mandate, an accountable owner,
the MCP tools it may call, and a fixed output schema, ``GroupReport``. A group
reads and compares through the simulation-mode MCP server and may append
PROPOSED actions; it never approves, commits or signs.

``ToolClient`` enforces the manifest: a call to a tool outside
``allowed_tools`` raises ``ToolNotPermitted`` before it reaches the server.
Every call is logged in the report.

No language model is involved (the repository's non-goals); the stable
contract (manifest, output schema, test set in
``simulation/fixtures/agents/expected/``) is what a future model-backed group
would have to re-qualify against. Clinical readiness has no source in
simulation mode, so it reports that gap and proposes nothing. Everything is
synthetic.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import sys
from typing import Any, Awaitable, Callable, Dict, List, Optional

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "packages/schemas")]

from pydantic import BaseModel, ConfigDict, Field, model_validator  # noqa: E402

from open_readiness_schemas.models import AgentRuntimeManifest  # noqa: E402

GROUPS_FIXTURE = ROOT / "simulation/fixtures/agents/groups.json"
DAY0 = datetime(2030, 1, 1, tzinfo=timezone.utc)
ORDER = ("threat_intelligence", "vaccine_platform_readiness", "cmc_quality", "manufacturing_supply",
         "clinical_readiness", "regulatory_ethics", "financing_access", "mission_planning", "evidence_assurance")


class ToolNotPermitted(PermissionError):
    """A group called an MCP tool its manifest does not allow."""


class GroupSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    mandate: str = Field(min_length=1)
    manifest: AgentRuntimeManifest


class GroupCatalog(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: int = 1
    synthetic_only: bool = True
    note: str
    evidence_stale_after_days: int = Field(ge=1)
    groups: List[GroupSpec]

    @model_validator(mode="after")
    def _nine(self) -> "GroupCatalog":
        names = [g.manifest.functional_group for g in self.groups]
        if sorted(names) != sorted(ORDER):
            raise ValueError(f"the catalog must hold exactly the nine groups {list(ORDER)}")
        for g in self.groups:
            if g.manifest.model_temperature != 0.0:
                raise ValueError("deterministic groups run at temperature 0")
        return self

    def by_group(self) -> Dict[str, GroupSpec]:
        return {g.manifest.functional_group: g for g in self.groups}


class Finding(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    code: str = Field(pattern=r"^[a-z_]+$")
    summary: str = Field(min_length=1, max_length=300)
    evidence_refs: List[str] = Field(default_factory=list)


class GroupReport(BaseModel):
    """The fixed output schema of every group."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    group: str
    agent_id: str
    provenance: str = "simulated"
    findings: List[Finding]
    proposals: List[str] = Field(default_factory=list, description="action ids, all PROPOSED")
    tools_called: List[str]


def load_catalog(path: Path = GROUPS_FIXTURE) -> GroupCatalog:
    return GroupCatalog.model_validate_json(Path(path).read_text(encoding="utf-8"))


class ToolClient:
    """Wraps an MCP ``ClientSession`` and enforces one group's manifest."""

    def __init__(self, session, manifest: AgentRuntimeManifest):
        self.session, self.manifest = session, manifest
        self.calls: List[str] = []

    async def call(self, name: str, **args) -> Dict[str, Any]:
        if name not in self.manifest.allowed_tools:
            raise ToolNotPermitted(f"{self.manifest.agent_id} may not call {name}")
        self.calls.append(name)
        result = await self.session.call_tool(name, args)
        if result.isError:
            raise RuntimeError(f"{name} failed: {result.content[0].text}")
        return result.structuredContent["result"]

    async def propose(self, title: str, rationale: str, evidence_refs: List[str], partner: str = "control") -> str:
        out = await self.call("propose_action", agent_group=self.manifest.functional_group, title=title,
                              rationale=rationale, executing_partner_id=partner, evidence_refs=evidence_refs)
        return out["action_id"]


def _age_days(observed_at: Optional[str]) -> Optional[float]:
    if observed_at is None:
        return None
    return (DAY0 - datetime.fromisoformat(observed_at.replace("Z", "+00:00"))).total_seconds() / 86400


# -- the nine groups -----------------------------------------------------------------
async def threat_intelligence(t: ToolClient, cat: GroupCatalog) -> tuple[List[Finding], List[str]]:
    s = (await t.call("scenario_brief"))["scenario"]
    p, timing = s["pathogen"], s["timing"]
    findings = [Finding(code="threat_framing", evidence_refs=[f"scenario:{s['scenario_id']}"],
                        summary=f"{p['archetype'].replace('_', ' ')}, novelty {p['novelty']}, sequence on day "
                                f"{p['sequence_available_day']}, warning signal {timing['signal']}")]
    proposals = []
    if p["novelty"] == "unknown":
        findings.append(Finding(code="novel_pathogen", summary="no family match: platform fit is unknown, plan for wide uncertainty"))
    if timing["signal"] != "cold_day0":
        when = timing.get("enhanced_assessment_trigger")
        proposals.append(await t.propose(
            "Review a move to enhanced assessment" + (f" at day {when}" if when is not None else " now"),
            f"Pre-Day-0 signal '{timing['signal']}'; an operating-state transition needs a named human.",
            [f"scenario:{s['scenario_id']}:timing"]))
    return findings, proposals


async def vaccine_platform_readiness(t: ToolClient, cat: GroupCatalog):
    s = (await t.call("scenario_brief"))["scenario"]
    nodes = (await t.call("list_nodes"))["nodes"]
    offline = {w["node"] for w in s["network_state"]["offline_schedule"] if w["from_day"] == 0 and w["to_day"] is None}
    counts = {p: sum(1 for n in nodes if p in n["platforms_installed"] and n["has_drug_substance_capacity"]
                     and n["id"] not in offline) for p in s["platform"]["candidate_platforms"]}
    findings = [Finding(code="eligible_sites_by_platform", summary=", ".join(f"{p}: {c}" for p, c in counts.items()),
                        evidence_refs=["list_nodes", f"scenario:{s['scenario_id']}:network_state"])]
    proposals = []
    if s["platform"]["selection_mode"] == "agent_choice":
        best = sorted(counts, key=lambda p: (-counts[p], p))[0]
        proposals.append(await t.propose(
            f"Select {best} as the response platform",
            f"Most sites able to run it that are not offline for the whole response ({counts[best]}); "
            "platform fit is not known to the control layer.", ["list_nodes", "scenario_brief"]))
    else:
        findings.append(Finding(code="platform_forced", summary=f"platform fixed at {s['platform']['forced_platform']}"))
    return findings, proposals


async def cmc_quality(t: ToolClient, cat: GroupCatalog):
    nodes = (await t.call("list_nodes"))["nodes"]
    findings, proposals = [], []
    for n in nodes:
        if not n["has_drug_substance_capacity"]:
            continue
        status = await t.call("get_attested_status", node_id=n["id"], day=0)
        evidence = [r["evidence"] for r in status["resources"]]
        ages = [_age_days(e["observed_at"]) for e in evidence if e]
        if not evidence or not any(evidence):
            findings.append(Finding(code="no_attested_evidence", evidence_refs=[f"attested:{n['id']}"],
                                    summary=f"{n['id']} ({n['data_maturity']}) attests no machine-readable evidence"))
            proposals.append(await t.propose(f"Request a structured attestation from {n['id']}",
                                             "Status cannot be checked without machine-readable evidence.",
                                             [f"attested:{n['id']}"], partner=n["id"]))
        elif max(ages) > cat.evidence_stale_after_days:
            findings.append(Finding(code="stale_evidence", evidence_refs=[f"attested:{n['id']}"],
                                    summary=f"{n['id']} evidence is {max(ages):.0f} days old"))
            proposals.append(await t.propose(f"Request re-attestation from {n['id']}",
                                             f"Evidence older than {cat.evidence_stale_after_days} days.",
                                             [f"attested:{n['id']}"], partner=n["id"]))
    if not findings:
        findings.append(Finding(code="evidence_current", summary="every attesting site has current evidence"))
    return findings, proposals


async def manufacturing_supply(t: ToolClient, cat: GroupCatalog):
    s = (await t.call("scenario_brief"))["scenario"]
    view = await t.call("assess_readiness", day=0)
    findings = [Finding(code="allocations", evidence_refs=["assess_readiness:0"],
                        summary="; ".join(f"{c} -> {slot}" for c, slot in sorted(view["allocations"].items()))
                        or "no programme allocated")]
    proposals = []
    for need in view["unresolved"]:
        findings.append(Finding(code="unresolved_need", evidence_refs=["assess_readiness:0"],
                                summary=f"{need['candidate_id']} unresolved ({need['state']})"))
        proposals.append(await t.propose(f"Find capacity for {need['candidate_id']}",
                                         f"The planner could not place it on day 0 (state {need['state']}).",
                                         ["assess_readiness:0"]))
    for shock in s["material_shocks"]:
        findings.append(Finding(code="material_shock", evidence_refs=[f"scenario:{s['scenario_id']}:material_shocks"],
                                summary=f"{shock['material']} lead time x{shock['lead_time_multiplier']}"))
        proposals.append(await t.propose(f"Secure a {shock['material'].replace('_', ' ')} buffer",
                                         f"Lead time multiplied by {shock['lead_time_multiplier']}.",
                                         [f"scenario:{s['scenario_id']}:material_shocks"]))
    return findings, proposals


async def clinical_readiness(t: ToolClient, cat: GroupCatalog):
    s = (await t.call("scenario_brief"))["scenario"]
    return [Finding(code="no_clinical_source", evidence_refs=[f"scenario:{s['scenario_id']}"],
                    summary="simulation mode exposes no clinical-trial readiness source; nothing to assess or propose")], []


async def regulatory_ethics(t: ToolClient, cat: GroupCatalog):
    cp = await t.call("critical_path")
    eua = cp["milestones"]["days_to_eua_dossier"]
    if not eua["feasible"]:
        return [Finding(code="dossier_infeasible", summary="EUA dossier milestone infeasible in the base case",
                        evidence_refs=["critical_path"])], []
    findings = [Finding(code="dossier_timing", evidence_refs=["critical_path"],
                        summary=f"EUA dossier at day {eua['days']:.0f} via {' > '.join(eua['critical_chain'])}")]
    proposals = []
    if eua["days"] >= 0.8 * 100:
        proposals.append(await t.propose("Open early regulator engagement on the dossier",
                                         f"The dossier milestone (day {eua['days']:.0f}) sits within 20% of the window.",
                                         ["critical_path:days_to_eua_dossier"]))
    return findings, proposals


async def financing_access(t: ToolClient, cat: GroupCatalog):
    sweep = await t.call("single_points_of_failure")
    resources = sorted({s["resource"] for s in sweep["spofs"]})
    findings = [Finding(code="spofs", summary=", ".join(resources) or "none", evidence_refs=["single_points_of_failure"])]
    proposals = [await t.propose(f"Funding review: remove the single point of failure on {r.replace('_', ' ')}",
                                 "Losing it breaks the 100-day window; a contribution mechanism or buy-down could add an alternative.",
                                 [f"spof:{r}"]) for r in resources]
    return findings, proposals


async def mission_planning(t: ToolClient, cat: GroupCatalog):
    """Describe today's resource state from public inputs, then ask the critical-path tool."""
    s = (await t.call("scenario_brief"))["scenario"]
    nodes = (await t.call("list_nodes"))["nodes"]
    gone = {w["node"] for w in s["network_state"]["offline_schedule"] if w["from_day"] == 0 and w["to_day"] is None}
    platform = s["platform"]["forced_platform"] or "MRNA"
    usable = sum(1 for n in nodes if platform in n["platforms_installed"] and n["has_drug_substance_capacity"]
                 and n["id"] not in gone)
    probe = await t.call("critical_path")
    site_slots = sorted(r for r in probe["resources"] if r.startswith("mrna_site"))
    unavailable = site_slots[usable:]
    multipliers = {r: m["lead_time_multiplier"] for m in s["material_shocks"] for r in probe["resources"]
                   if r.startswith(m["material"])}
    cp = await t.call("critical_path", unavailable_resources=unavailable, resource_multipliers=multipliers)
    lot = cp["milestones"]["days_to_first_gmp_lot"]
    sweep = await t.call("single_points_of_failure", unavailable_resources=unavailable)
    sites = sorted({x["resource"] for x in sweep["spofs"] if x["resource"].startswith("mrna_site")})
    seq = s["pathogen"]["sequence_available_day"]
    answer = (f"first GMP lot about day {lot['days'] + seq:.0f} (sequence on day {seq}, expected durations, "
              f"{usable} usable {platform} site(s), shocks {multipliers or 'none on the path'}); critical chain "
              f"{' > '.join(lot['critical_chain'])}") if lot["feasible"] else \
        f"first GMP lot infeasible: blocked by {', '.join(sorted(cp['blocked']))}"
    findings = [Finding(code="how_many_days", summary=answer[:300],
                        evidence_refs=["scenario_brief", "list_nodes", "critical_path"])]
    proposals = [await t.propose(f"Pre-position an alternative to {s.replace('_', ' ')}",
                                 "A single site on the critical path breaks the window if lost.", [f"spof:{s}"])
                 for s in sites]
    return findings, proposals


async def evidence_assurance(t: ToolClient, cat: GroupCatalog):
    summary = await t.call("evidence_record_summary")
    findings = [Finding(code="record_audit", evidence_refs=["evidence_record_summary"],
                        summary=f"{summary['rows']} rows, chain {'intact' if summary['chain_intact'] else 'BROKEN'}, "
                                f"{summary['proposals_pending']} proposals pending, verified actions "
                                f"{summary['readiness_metric']['verified_actions']}")]
    if summary["readiness_metric"]["verified_actions"]:
        findings.append(Finding(code="metric_moved_in_simulation", summary="readiness metric moved on a simulated record"))
    return findings, []


WORKERS: Dict[str, Callable[[ToolClient, GroupCatalog], Awaitable]] = {
    "threat_intelligence": threat_intelligence, "vaccine_platform_readiness": vaccine_platform_readiness,
    "cmc_quality": cmc_quality, "manufacturing_supply": manufacturing_supply, "clinical_readiness": clinical_readiness,
    "regulatory_ethics": regulatory_ethics, "financing_access": financing_access, "mission_planning": mission_planning,
    "evidence_assurance": evidence_assurance,
}


async def run_group(session, spec: GroupSpec, catalog: GroupCatalog) -> GroupReport:
    tools = ToolClient(session, spec.manifest)
    findings, proposals = await WORKERS[spec.manifest.functional_group](tools, catalog)
    return GroupReport(group=spec.manifest.functional_group, agent_id=spec.manifest.agent_id, findings=findings,
                       proposals=proposals, tools_called=tools.calls)


async def run_all(session, catalog: Optional[GroupCatalog] = None) -> List[GroupReport]:
    """Run the nine groups in a fixed order (evidence assurance last, so it audits the others' proposals)."""
    catalog = catalog or load_catalog()
    specs = catalog.by_group()
    return [await run_group(session, specs[g], catalog) for g in ORDER]


__all__ = ["Finding", "GroupCatalog", "GroupReport", "GroupSpec", "ORDER", "ToolClient", "ToolNotPermitted",
           "WORKERS", "load_catalog", "run_all", "run_group"]
