"""Per-role players in the mock Day-0 exercise: one scripted player per accountable role.

By default one scripted player (``simulation/fixtures/day0/players/``) decides
every proposal. A **team** (``simulation/fixtures/day0/teams/*.json``) instead
names a player for each accountable role, with a default player for any role it
does not name, so a careless manufacturing and supply lead can be tested beside
a careful vaccine and platform readiness lead.

- **Roles** are the identities holding ``approver:<group>`` (or ``approver:*``,
  the exercise director) in the dashboard role book
  (``simulation/fixtures/dashboard/roles.json``), the same accountable roles the
  decision-load measure uses (``simulation/day0/decision_load.py``). A team that
  names any other identity is rejected.
- **Routing**: each proposal, and each batch decision, goes to the player of the
  role it is routed to, exactly as decision_load routes it. A player decides
  the proposals on its role's desk in proposal order, so a rule such as
  ``approve_first`` (one booking per shared line) applies within one desk.
- **Attribution**: the outcome row records, per role, which player decided and
  how many items it approved, declined or never saw (system view, no hidden
  truth). After the truth is revealed, the rubric attributes decision quality
  per role (``simulation/day0/rubric.py``: ``role_attribution``) and names the
  role(s) responsible for each human-decision dimension below 3.

A team only changes who decides; it adds no numeric assumption. Synthetic
throughout: the roles are synthetic role ids and the players are scripts, not
people. Their approvals are simulations, not human authorizations.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import sys
from typing import Dict, Literal, Mapping, Optional, Sequence, Union

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "packages/schemas")]

from pydantic import BaseModel, ConfigDict, Field  # noqa: E402

from simulation.day0.decision_load import load_owners  # noqa: E402
from simulation.day0.injects import Decision, Player, Proposal, decide, load_player  # noqa: E402

TEAMS = ROOT / "simulation/fixtures/day0/teams"


class TeamSpec(BaseModel):
    """A team fixture: player file per accountable role, plus a default. Player paths are repository-relative."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    schema_version: Literal[1] = 1
    synthetic_only: Literal[True] = True
    team_id: str = Field(pattern=r"^synthetic_team_[a-z0-9_]+$")
    note: str = Field(min_length=1)
    default_player: str = Field(min_length=1)
    roles: Dict[str, str] = Field(default_factory=dict)


@dataclass(frozen=True)
class Team:
    """A resolved team: the default player and the player of each named role."""

    team_id: str
    default: Player
    players: Mapping[str, Player] = field(default_factory=dict)

    def player_for(self, role: str) -> Player:
        return self.players.get(role, self.default)

    def describe(self) -> dict:
        """What goes on the evidence record: player ids only, never the rules."""
        return {"team_id": self.team_id, "default_player": self.default.player_id,
                "roles": {role: p.player_id for role, p in sorted(self.players.items())}}


Actor = Union[Player, Team]


def load_team(path: Path, owners: Optional[Dict[str, str]] = None) -> Team:
    """Load and resolve a team fixture; every named role must be an accountable role in the role book."""
    spec = TeamSpec.model_validate_json(Path(path).read_text(encoding="utf-8"))
    accountable = set((owners or load_owners()).values())
    unknown = sorted(set(spec.roles) - accountable)
    if unknown:
        raise ValueError(f"team {spec.team_id} names role(s) that hold no approver role in the role book: {unknown}")
    return Team(team_id=spec.team_id, default=load_player(ROOT / spec.default_player),
                players={role: load_player(ROOT / p) for role, p in sorted(spec.roles.items())})


def actor_id(actor: Actor) -> str:
    """The id that names the exercise: the player id, or the team id."""
    return actor.player_id if isinstance(actor, Player) else actor.team_id


def player_id_for(actor: Actor, role: str) -> str:
    return actor.player_id if isinstance(actor, Player) else actor.player_for(role).player_id


def decide_routed(actor: Actor, proposals: Sequence[Proposal], role_of: Mapping[str, str]) -> Dict[str, Decision]:
    """Each proposal decided by the player of its role. A single player decides them all at once, as before."""
    if isinstance(actor, Player):
        return decide(actor, proposals)
    desks: Dict[str, list] = {}
    for p in proposals:
        desks.setdefault(role_of[p.proposal_id], []).append(p)
    decisions: Dict[str, Decision] = {}
    for role, items in desks.items():
        decisions.update(decide(actor.player_for(role), items))
    return {p.proposal_id: decisions[p.proposal_id] for p in proposals}


def decisions_by_role(actor: Team, slots: Sequence[dict], decisions: Mapping[str, str]) -> Dict[str, dict]:
    """Per role (system view, no truth): who decided, and items approved, declined and never put to them."""
    out: Dict[str, dict] = {}
    for role in sorted({s["role"] for s in slots}):
        mine = [s for s in slots if s["role"] == role]
        decided = [s for s in mine if s["surfaced_day"] is not None]
        out[role] = {"player_id": actor.player_for(role).player_id, "items": len(mine), "decided": len(decided),
                     "approved": sum(1 for s in decided if decisions[s["proposal_id"]] == "approve"),
                     "declined": sum(1 for s in decided if decisions[s["proposal_id"]] == "decline"),
                     "deferred": len(mine) - len(decided)}
    return out


__all__ = ["Actor", "TEAMS", "Team", "TeamSpec", "actor_id", "decide_routed", "decisions_by_role", "load_team",
           "player_id_for"]
