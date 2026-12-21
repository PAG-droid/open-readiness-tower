"""Language-model persona policy behind the rule-based policy's interface (design Part VI 5.1, 5.3, 5.5).

This is the only place in the repository where a language model may act, and
it acts only as a *synthetic* partner (decision T1, 2026-12-21):

- ``LLMBehaviourPolicy.respond`` has the same signature as
  ``RuleBasedPolicy.respond``. Whatever it returns passes through
  ``simulation.behaviour.validator.enforce`` inside ``negotiate`` before it has
  any effect, so a model that proposes ``share_raw`` or an unfunded climb is
  overridden and the override is logged.
- The persona is built only from the archetype and the partner's sampled
  parameters (``build_persona``). No real partner data enters a prompt.
- Every response is stored by the SHA-256 of (model, prompt version, system
  prompt, user prompt) in a ``ResponseStore``. A run that finds every prompt in
  its store needs no network and no credentials, and replays identically; CI
  runs only that way. A prompt missing from the store raises
  ``MissingRecording`` unless a live recorder is attached.
- The live recorder (``AnthropicRecorder``) is optional: it imports the
  ``anthropic`` SDK lazily, only when a recording run is requested, and the SDK
  is an optional extra (``pip install .[llm]``). Each stored response notes its
  ``source``: ``recorded_model`` (from the API) or ``scripted_stub`` (a test
  double that is not model output).
- Nothing here imports from, or is imported by, ``services/`` or ``packages/``
  (an import-boundary test enforces it). Behavioural outputs never move a
  readiness metric.

Everything is synthetic and illustrative. A recorded answer is a hypothesis
about behaviour, never a real partner's decision.
"""

from __future__ import annotations

from hashlib import sha256
import json
from pathlib import Path
import sys
from typing import Callable, Dict, Literal, Optional, Tuple, get_args

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "packages/schemas")]

from pydantic import BaseModel, ConfigDict, Field, ValidationError  # noqa: E402

from open_readiness_schemas.partners import PartnerParameterDraw, VirtualPartner  # noqa: E402
from simulation.behaviour.ladder import RUNG_NAMES, Ask, ConditionCode, Decision, Response  # noqa: E402

PROMPT_VERSION = "persona-v1"
DEFAULT_MODEL = "claude-opus-5-5"
Source = Literal["recorded_model", "scripted_stub"]

MUST_HONOUR = (
    "Raw records never leave the node, regardless of the ask.",
    "Climb at most one rung, and only if the ask offers a concrete return AND funds the running cost.",
    "A request that needs a bilateral IP agreement is declined.",
    "Under disruption, responsiveness follows your disruption setting.",
)

RESPONSE_SCHEMA = {
    "type": "object",
    "properties": {
        "decision": {"type": "string", "enum": list(get_args(Decision))},
        "rung_after": {"type": "integer", "enum": [1, 2, 3, 4]},
        "conditions": {"type": "array", "items": {"type": "string", "enum": list(get_args(ConditionCode))}},
        "rationale": {"type": "string"},
    },
    "required": ["decision", "rung_after", "conditions", "rationale"],
    "additionalProperties": False,
}


class MissingRecording(LookupError):
    """A prompt is not in the response store and no live recorder is attached."""


class ModelRefusal(RuntimeError):
    """The live model declined to answer (``stop_reason == "refusal"``)."""


# -- persona and prompt ---------------------------------------------------------
def build_persona(partner: VirtualPartner, draw: PartnerParameterDraw, rung_before: int) -> dict:
    """Archetype and sampled parameters only; values rounded so prompts are stable and compact."""
    beh = partner.behaviour
    return {
        "partner_id": partner.id,
        "role": f"Quality and digital lead at {partner.label}",
        "archetype": partner.archetype,
        "sharing_ladder_rung": rung_before,
        "rung_meaning": RUNG_NAMES[rung_before],
        "willingness_to_federate": round(draw.willingness_to_federate, 2),
        "trust_in_host": round(draw.trust_in_host, 2),
        "negotiation_style": beh.negotiation_style,
        "running_cost_sensitivity": beh.running_cost_sensitivity,
        "responsiveness_under_disruption": beh.responsiveness_under_disruption,
    }


SYSTEM_PROMPT = (
    "You role-play a SYNTHETIC manufacturing partner in a simulation of a vaccine-readiness network. "
    "Assert nothing about any real organisation. Decide, in character, how this site answers one request "
    "from the network host, protecting the site's interests.\n\n"
    "Sharing ladder: rung 1 = local tool only, nothing shared; rung 2 = low-sensitivity artifacts and "
    "summaries; rung 3 = attested status and summaries; rung 4 = federated queries, raw records stay on site.\n\n"
    "Rules you must honour:\n- " + "\n- ".join(MUST_HONOUR) + "\n\n"
    "Answer with: decision (share_raw, share_summary, share_attested or decline), rung_after (1-4), "
    "conditions (codes for what the site would need to go further; empty if none) and a one-sentence rationale."
)


def build_prompt(partner: VirtualPartner, draw: PartnerParameterDraw, rung_before: int, ask: Ask) -> Tuple[str, str]:
    persona = build_persona(partner, draw, rung_before)
    user = ("Persona:\n" + json.dumps(persona, sort_keys=True, indent=1)
            + "\n\nRequest from the host:\n" + json.dumps(ask.model_dump(), sort_keys=True, indent=1))
    return SYSTEM_PROMPT, user


def prompt_key(model: str, system: str, user: str) -> str:
    return sha256(json.dumps([model, PROMPT_VERSION, system, user]).encode("utf-8")).hexdigest()


# -- response store ---------------------------------------------------------------
class StoredResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    source: Source
    model: str
    response: dict


class ResponseStore(BaseModel):
    """Recorded responses keyed by prompt hash. Synthetic; never real partner decisions."""

    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[1] = 1
    synthetic_only: Literal[True] = True
    prompt_version: str = PROMPT_VERSION
    model: str = DEFAULT_MODEL
    responses: Dict[str, StoredResponse] = Field(default_factory=dict)

    @classmethod
    def load(cls, path: Path) -> "ResponseStore":
        return cls.model_validate_json(Path(path).read_text(encoding="utf-8"))

    def save(self, path: Path) -> None:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        data = json.loads(self.model_dump_json())
        Path(path).write_text(json.dumps(data, indent=1, sort_keys=True) + "\n", encoding="utf-8", newline="\n")

    def sha256(self) -> str:
        return sha256(json.dumps(json.loads(self.model_dump_json()), sort_keys=True).encode("utf-8")).hexdigest()

    def sources(self) -> Dict[str, int]:
        counts: Dict[str, int] = {}
        for item in self.responses.values():
            counts[item.source] = counts.get(item.source, 0) + 1
        return dict(sorted(counts.items()))


# -- recorders ----------------------------------------------------------------------
Recorder = Callable[[str, str], Tuple[dict, Source]]


class AnthropicRecorder:
    """Ask the live model for one answer. Needs ``pip install .[llm]`` and credentials (``ant auth login``)."""

    def __init__(self, model: str = DEFAULT_MODEL, effort: str = "low", max_tokens: int = 2048):
        import anthropic  # optional extra; imported only for a recording run

        self.client = anthropic.Anthropic()
        self.model, self.effort, self.max_tokens = model, effort, max_tokens

    def __call__(self, system: str, user: str) -> Tuple[dict, Source]:
        response = self.client.beta.messages.create(
            model=self.model,
            max_tokens=self.max_tokens,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            system=system,
            messages=[{"role": "user", "content": user}],
            output_config={"effort": self.effort, "format": {"type": "json_schema", "schema": RESPONSE_SCHEMA}},
        )
        if response.stop_reason == "refusal":
            raise ModelRefusal(f"model declined to role-play (category {getattr(response.stop_details, 'category', None)})")
        text = next(b.text for b in response.content if b.type == "text")
        return json.loads(text), "recorded_model"


# -- the policy ----------------------------------------------------------------------
class LLMBehaviourPolicy:
    """Same interface as ``RuleBasedPolicy``; answers come from the store, or from a recorder when attached."""

    def __init__(self, store: ResponseStore, recorder: Optional[Recorder] = None):
        self.store = store
        self.recorder = recorder
        self.malformed = 0

    def respond(self, partner: VirtualPartner, draw: PartnerParameterDraw, rung_before: int, ask: Ask) -> Response:
        system, user = build_prompt(partner, draw, rung_before, ask)
        key = prompt_key(self.store.model, system, user)
        stored = self.store.responses.get(key)
        if stored is None:
            if self.recorder is None:
                raise MissingRecording(f"no recorded response for prompt {key[:16]} ({partner.id}); "
                                       "record with a live model or use the rule-based policy")
            payload, source = self.recorder(system, user)
            stored = StoredResponse(source=source, model=self.store.model, response=payload)
            self.store.responses[key] = stored
        try:
            data = dict(stored.response)
            data["rationale"] = str(data.get("rationale", ""))[:240]
            return Response.model_validate(data)
        except ValidationError:
            # Malformed output: the partner is treated as declining, and the count is reported.
            self.malformed += 1
            return Response(decision="decline", rung_after=rung_before, conditions=(),
                            rationale="unparseable model output; treated as decline")

    def identity(self) -> dict:
        return {"kind": "llm_persona", "model": self.store.model, "prompt_version": self.store.prompt_version,
                "store_sha256": self.store.sha256(), "store_sources": self.store.sources()}


__all__ = [
    "AnthropicRecorder",
    "DEFAULT_MODEL",
    "LLMBehaviourPolicy",
    "MissingRecording",
    "ModelRefusal",
    "PROMPT_VERSION",
    "RESPONSE_SCHEMA",
    "ResponseStore",
    "build_persona",
    "build_prompt",
    "prompt_key",
]
