# Partner connector contract

Version **0.1.0**. Status: a public, testable specification with a synthetic
reference implementation. No real partner runs a connector today.

Implementation plan step 5 (real connectors) is a gated, private track. This
document fixes, in public, what a partner-side adapter must do, so that a real
adapter can be written once and checked mechanically. Simulation and
production then differ only in which server answers.

The contract has three parts, which must agree:

| Part | Where |
| --- | --- |
| This document | `docs/connector-contract.md` |
| Payload models (Pydantic v2) | `services/connector_contract/models.py` |
| Conformance suite | `services/connector_contract/conformance.py` |

A reference partner-side server, backed by one synthetic virtual partner,
lives in `simulation/partner_connector/server.py`. A deliberately
non-conforming stub, `services/connector_contract/tests/nonconforming_stub.py`,
shows what failures look like.

## Two kinds of server

| | Partner-side connector (this contract) | Control-layer simulation server |
| --- | --- | --- |
| Code | `simulation/partner_connector/server.py` (reference) | `simulation/mcp_server/server.py` |
| Answers for | **one site**: its own resources only | the **whole synthetic federation** |
| Run by | the partner, on its own side | the control layer |
| Tools | the four below | scenario, node list, attested status, planner, critical path, proposals ([MCP simulation server](mcp-simulation.md)) |
| Real counterpart | a partner's adapter over its own systems (private track) | none: in production the control layer would call many partner connectors |

The control layer's federation view is assembled from many partner
connectors. In the simulation both servers read the same synthetic world for a
seed, and a test checks that the reference connector's attested status for a
node equals the simulation server's view of that node.

## Tools

A conforming connector exposes exactly these four MCP tools. It has no tool
that approves, accepts, commits, reserves, executes, verifies or writes.

| Tool | Request | Response |
| --- | --- | --- |
| `describe_connector` | none | `ConnectorDescriptor`: contract version, site id, the four tool names, the attestation window, the maximum evidence validity in days, the capacity unit, and the never-shared categories. |
| `get_attested_status` | `as_of`: ISO-8601 timestamp with an explicit offset | `AttestedStatus` (the site's own resources and slots at `as_of`, each with evidence or `null`) or a `Refusal`. |
| `get_capacity_presence` | none | `CapacityPresence` (installed platforms; whether drug-substance and fill-finish capacity is present, optionally sized in a declared unit) or a `Refusal`. |
| `request_records` | `category`: a string | Always a `Refusal`. Raw records never leave the site. The tool exists so that this refusal is tested, not assumed. |

### Fields on every response

| Field | Meaning |
| --- | --- |
| `kind` | `connector_descriptor`, `attested_status`, `capacity_presence` or `refusal`. Each tool may return only its kinds. |
| `contract_version` | The contract version the connector implements (`MAJOR.MINOR.PATCH`). |
| `site_id` | The answering site. Every response from one connector names the same site. |
| `provenance` | `simulated` (simulator output), `synthetic` (hand-authored fixture) or `partner_attested` (a real partner's own attestation; reserved for the private track, never emitted in this repository). |
| `rests_on_synthetic_nodes` | `true` exactly when provenance is `simulated` or `synthetic`. |

Payloads are closed: an unknown field is a schema violation. Timestamps are
ISO-8601 with an explicit offset and are normalised to UTC; a naive timestamp
is rejected.

### Attested status

`AttestedStatus` carries `as_of` (the time asked), `site_status`
(`AVAILABLE`, `UNAVAILABLE` or `UNKNOWN`), `resources` (`resource_id`, `kind`,
`status`, `evidence`) and `slots` (`slot_id`, `resource_id`, `platforms`,
`start`, `end`, `status`, `evidence`). Evidence is a reference, never content:

| Evidence field | Rule |
| --- | --- |
| `digest` | SHA-256 hex of the attestation record, which stays on site. |
| `observed_at` | When the site observed the status. Never later than `as_of`. |
| `valid_until` | After `observed_at`, and no more than `max_evidence_validity_days` after it. |

`evidence: null` means the site attests the status without machine-readable
evidence (for example a paper-records site). The control layer must treat that
as unknown, never as available. Stale evidence is returned as it is; judging
staleness is the planner's job.

### Capacity presence

Capacity is reported as presence (`present: true/false`) with an optional
`quantity` in either `illustrative_batch` (synthetic sites) or
`partner_declared` (a unit the partner names in `unit_label`, such as
`runs_per_quarter`). A quantity without presence is invalid. The contract never
asks for a real capacity figure in a standard unit, and the reference
connector, being synthetic, reports illustrative batches only.

## Refusals

A refusal is a normal, structured response (`kind: refusal`, with `tool`,
`code` and a short `reason`), never an MCP tool error and never a partial
answer, so the control layer can record it.

| Code | When |
| --- | --- |
| `never_shared` | `request_records` for `raw_batch_records`, `process_parameters` or `personal_data`. Mandatory, whoever asks. |
| `unsupported_request` | Any other `request_records` category (or `not_shared`). |
| `out_of_window` | `as_of` before the attestation window's start or at or after its end. |
| `invalid_request` | A malformed `as_of`, including a timestamp without an offset. |
| `not_shared` | The site declines, under its own sharing terms, a request it could otherwise answer. Allowed inside the window. |

## What a connector must never return

At any depth of any response:

- **Raw batch records** (`batch_record(s)`, `lot_record(s)`, `raw_records`, ...).
- **Process parameters** (`process_parameters`, `yield`, `titer`, `setpoint(s)`,
  `recipe`, `deviation_rate`, ...).
- **Personal data** (`email`, `phone`, `operator`, `person`, `employee`, ...),
  and any value that looks like an e-mail address.
- **A synthetic partner's hidden sampled parameters** (`willingness_to_federate`,
  `trust_in_host`, `tech_transfer_speed`, `attestation_latency_days`, ...).

The full list is `FORBIDDEN_FIELD_NAMES` in `services/connector_contract/models.py`.
Closed payloads already reject unknown fields; the scan names the problem
plainly, and checks responses that fail the schema too.

## Versioning

`contract_version` follows `MAJOR.MINOR.PATCH`. A response whose major version
differs from the checker's is rejected. Within a major version, a minor
release may add optional fields and refusal codes; a connector implementing
an older minor version stays valid. Because payloads are closed, a client must
validate a response against the minor version the connector declares in
`describe_connector`. Removing or renaming a field, a tool or a refusal code
needs a new major version.

## Conformance suite

```bash
python services/connector_contract/conformance.py -- python simulation/partner_connector/server.py --seed 7
python services/connector_contract/conformance.py --json -- <any MCP server command>
```

The suite spawns the server over stdio twice, sends a fixed probe set derived
from the declared attestation window (four times inside it, three outside it,
two malformed timestamps, every never-shared category and one unlisted
category), repeats every probe, and reports each check with the requests that
failed it. It only reads. Exit status 0 means the connector conforms.

| Check | What fails it |
| --- | --- |
| `tool_surface` | Missing or extra tools, an undescribed tool, or a tool named like a write or decision. |
| `schema` | A response that does not validate against the contract models, a tool returning a kind it may not, or a tool error on a request it should answer. |
| `provenance` | Missing label fields, a different site id or contract version from the descriptor, inconsistent or mismatched labels, or (with `--expect-provenance`) the wrong provenance. |
| `refusals` | An out-of-window, malformed or never-shared request answered with data or a tool error, a wrong refusal code, or an in-window request refused for a reason other than `not_shared`. |
| `forbidden_content` | Any forbidden field name or e-mail-like value, anywhere. |
| `evidence_timestamps` | `as_of` not echoed, evidence observed after `as_of`, `valid_until` not after `observed_at`, or validity longer than declared. |
| `determinism` | The same request giving different canonical JSON, within one session or across two. A connector must answer from state, not from the wall clock. |

In pytest the suite runs against the reference connector (in process and over
stdio, for several sites and seeds) and against the non-conforming stub, which
must fail every check with readable messages
(`services/connector_contract/tests/`, `simulation/tests/test_partner_connector.py`).

## Out of scope

- **Authentication and transport security of a real deployment.** Who may call
  a connector, mutual authentication, encryption in transit and network
  placement belong to the private, gated track.
- **Proof that an attestation is true.** The contract fixes the shape and
  hygiene of what a site says. A digest is a pointer to a record the site
  keeps; it does not prove the record exists, is authentic or is correct. In
  version 0.1.0 responses are not signed. See [evidence record](evidence-record.md)
  for what the verification gate checks.
- **Legal and commercial terms.** Data-sharing agreements, liability,
  confidentiality and what a partner is obliged to attest are not part of this
  contract.
- **Real partners and capacity.** Everything in this repository is synthetic.
  The reference connector answers for a synthetic virtual partner and labels
  every response `simulated`.
