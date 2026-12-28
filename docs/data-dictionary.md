# Synthetic Fixture Data Dictionary

Reference for the Phase 1 data contracts defined in
`packages/schemas/open_readiness_schemas/models.py` and used by the synthetic
outbreak fixtures (`simulation/fixtures/mock_data.json`,
`capacity_shortage.json`, `platform_mismatch.json`) and
`services/constraint_solver/solver.py`.

All examples on this page are synthetic.

## `CandidateIntervention`

Represents a synthetic vaccine or therapeutic candidate requiring bioreactor
capacity.

| Field | Type | Units | Required / Default | Synthetic example |
| --- | --- | --- | --- | --- |
| `candidate_id` | `str` | — | Required | `"cand_vax_alpha"` |
| `threat_pathogen_family` | `str` | — | Required | `"Henipavirus"` |
| `platform` | `ProductionPlatform` | — | Required | `"MRNA"` |
| `target_dose_count` | `int` (`> 0`) | doses | Required | `1000000` |
| `bioreactor_volume_liters_required` | `float` (`> 0`, finite) | liters (L) | Required | `2000.0` |
| `storage_temp_celsius` | `float` | °C | Required | `-80.0` |
| `regulatory_target_regions` | `list[str]` | — | Required | `["WHO", "EMA"]` |
| `timestamp_emitted` | `datetime` | UTC | Default: `naive_utc_now()` | `"2026-04-01T00:00:00"` |

## `ManufacturingCapacitySlot`

Represents a synthetic manufacturing bioreactor window declared by a partner
facility.

| Field | Type | Units | Required / Default | Synthetic example |
| --- | --- | --- | --- | --- |
| `slot_id` | `str` | — | Required | `"slot_bioreactor_01"` |
| `facility_id` | `str` | — | Required | `"facility_north_01"` |
| `facility_country` | `str` | ISO-like code | Required | `"DE"` |
| `supported_platforms` | `list[ProductionPlatform]` | — | Required | `["MRNA", "RECOMBINANT_PROTEIN"]` |
| `bioreactor_capacity_liters` | `float` (`> 0`, finite) | liters (L) | Required | `2000.0` |
| `window_start` | `datetime` | UTC | Required | `"2026-04-10T00:00:00Z"` |
| `window_end` | `datetime` | UTC | Required (`> window_start`) | `"2026-05-10T00:00:00Z"` |
| `status` | `SlotStatus` | — | Default: `"AVAILABLE"` | `"AVAILABLE"` |
| `evidence_hash` | `str` | — | Required | `"sha256_mock_proof_slot1"` |
| `evidence_expires_at` | `datetime` | UTC | Required | `"2026-07-01T00:00:00Z"` |
| `allocated_candidate_id` | `str \| None` | — | Default: `None` | `null` |

## Enumerations

### `ProductionPlatform`

Allowed values: `MRNA`, `VIRAL_VECTOR`, `RECOMBINANT_PROTEIN`,
`MONOCLONAL_ANTIBODY`, `SMALL_MOLECULE`.

### `SlotStatus`

Allowed values: `AVAILABLE`, `RESERVED`, `MAINTENANCE`, `CONFLICT_FLAGGED`,
`EXPIRED`. The Phase 1 allocator (`BioreactorAllocationSolver.solve`) only
allocates slots whose status is `AVAILABLE`.

## Dates and placeholder evidence strings

- **Date normalization:** `window_start`, `window_end`, and
  `evidence_expires_at` pass through `as_utc()` in `models.py`; naive datetimes
  are interpreted as UTC. `validate_window` enforces `window_end > window_start`
  in UTC.
- **Placeholder evidence strings:** Fixture values such as
  `"sha256_mock_proof_slot1"` are synthetic placeholders, not real cryptographic
  proofs.

## Enforced now vs. planned validation

| Check | Status today |
| --- | --- |
| Positive `target_dose_count`, positive finite volumes/capacities | Enforced by Pydantic v2 field validators (`gt=0`, `allow_inf_nan=False`). |
| `window_end > window_start` in UTC | Enforced by `ManufacturingCapacitySlot.validate_window`. |
| Platform compatibility, sufficient capacity, `status == AVAILABLE`, expired `evidence_expires_at` exclusion | Enforced by `BioreactorAllocationSolver.solve`. |
| Independent cryptographic verification of `evidence_hash` or partner signatures | **Not implemented** in the allocator or for these fixture strings. The evidence record's verification gate checks Ed25519 signatures on operational evidence against a key registry, with synthetic keys only ([connector contract](connector-contract.md#signed-attestations)); real partner keys are Phase 3 work. |
| Cold-storage compatibility (`storage_temp_celsius`) in Phase 1 solver | **Not enforced** by default in `BioreactorAllocationSolver.solve`. Enforced only when a caller passes the opt-in `dependencies` argument, which runs the fixed-window planner's dependency checks (`services/constraint_solver/readiness.py`) against stated cold-storage resources. |
| Automated reservation decay marking slots `EXPIRED` | **Not implemented** (planned for Phase 3). |
