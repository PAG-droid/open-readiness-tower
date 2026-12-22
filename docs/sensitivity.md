# Sensitivity Analysis: First GMP Lot vs. EUA Dossier

> **Synthetic and uncalibrated:** Every figure on this page comes from synthetic,
> uncalibrated parameters (`output confidence: low`). Numbers will change whenever
> the network model or parameter assumptions change, and they are **not a
> forecast** or real manufacturing capacity.

## How to run the analysis

`simulation/monte_carlo/sensitivity.py` performs one-at-a-time tornado
sensitivity over the registered distributions in
`simulation/register/register.json`:

```bash
python simulation/monte_carlo/sensitivity.py \
  --arm simulation/fixtures/monte_carlo/arm_4_nodes.json \
  --n 56 --base-seed 7 \
  --out artifacts/monte-carlo/sensitivity-lot.json

python simulation/monte_carlo/sensitivity.py \
  --arm simulation/fixtures/monte_carlo/arm_4_nodes.json \
  --n 56 --base-seed 7 \
  --milestone days_to_eua_dossier \
  --out artifacts/monte-carlo/sensitivity-eua.json
```

Running each command twice produces byte-identical JSON output (verified with
`cmp -s`).

## How to read the output

- **Swing (days):** For each registered distribution, the runner pins that
  parameter to its 10th percentile and its 90th percentile on the exact same
  replicates (common random numbers) and measures the difference in the
  milestone's p50 (`|p50(p90) - p50(p10)|`).
- **Why an unread parameter shows exactly `0`:** A pinned parameter still
  consumes its random draw from its named stream, so downstream draws do not
  shift. Any assumption the network model does not read for that arm or
  milestone therefore produces an exact `0.0 d` swing rather than Monte-Carlo
  noise.
- **`drives_low_confidence`:** An uncalibrated registered parameter whose p50
  swing is at least `2.0` days is flagged `drives_low_confidence`. These are the
  first assumptions to verify when calibrating against real partner data.

## Top ten parameters (commit `58e03aa`, `--arm arm_4_nodes.json --n 56 --base-seed 7`)

### `days_to_first_gmp_lot` (baseline p50 `81.725 d`)

| Rank | Parameter ID | Swing (days) | Flag |
| ---: | --- | ---: | --- |
| 1 | `archetype.regional_mrna_dcvm.capability.tech_transfer_speed` | `22.294` | `drives_low_confidence` |
| 2 | `archetype.established_dcvm_highvolume.capability.tech_transfer_speed` | `12.424` | `drives_low_confidence` |
| 3 | `graph.reference_100d_sampled.ctm_manufacture.duration` | `8.015` | `drives_low_confidence` |
| 4 | `graph.reference_100d_sampled.process_setup.duration` | `6.929` | `drives_low_confidence` |
| 5 | `axes.sequence_available_day` | `6.000` | `drives_low_confidence` |
| 6 | `archetype.regional_mrna_dcvm.capability.platform_fit.MRNA` | `5.564` | `drives_low_confidence` |
| 7 | `graph.reference_100d_sampled.antigen_design.duration` | `4.483` | `drives_low_confidence` |
| 8 | `graph.reference_100d_sampled.gmp_lot_released.duration` | `3.977` | `drives_low_confidence` |
| 9 | `graph.reference_100d_sampled.analytical_release.duration` | `3.921` | `drives_low_confidence` |
| 10 | `axes.material_shocks.lead_time_multiplier` | `3.869` | `drives_low_confidence` |

### `days_to_eua_dossier` (baseline p50 `87.044 d`)

| Rank | Parameter ID | Swing (days) | Flag |
| ---: | --- | ---: | --- |
| 1 | `archetype.regional_mrna_dcvm.capability.tech_transfer_speed` | `21.678` | `drives_low_confidence` |
| 2 | `archetype.established_dcvm_highvolume.capability.tech_transfer_speed` | `12.200` | `drives_low_confidence` |
| 3 | `graph.reference_100d_sampled.process_setup.duration` | `6.928` | `drives_low_confidence` |
| 4 | `graph.reference_100d_sampled.ctm_manufacture.duration` | `6.881` | `drives_low_confidence` |
| 5 | `axes.sequence_available_day` | `5.295` | `drives_low_confidence` |
| 6 | `archetype.regional_mrna_dcvm.capability.platform_fit.MRNA` | `4.160` | `drives_low_confidence` |
| 7 | `graph.reference_100d_sampled.gmp_lot_released.duration` | `4.158` | `drives_low_confidence` |
| 8 | `axes.material_shocks.lead_time_multiplier` | `4.071` | `drives_low_confidence` |
| 9 | `graph.reference_100d_sampled.analytical_release.duration` | `3.922` | `drives_low_confidence` |
| 10 | `graph.reference_100d_sampled.antigen_design.duration` | `3.724` | `drives_low_confidence` |

## Comparing the two milestones

- **Identical top-ten set:** Both milestones depend on the exact same ten
  uncalibrated assumptions (all flagged `drives_low_confidence`), dominated by
  tech-transfer speed at the regional mRNA and high-volume DCVM archetypes.
  Calibrating those top parameters improves confidence for both milestones at
  once.
- **Ranking differences within the top ten:**
  - `process_setup.duration` (#3) moves slightly ahead of `ctm_manufacture.duration` (#4) for `days_to_eua_dossier`.
  - `gmp_lot_released.duration` (#7) and `axes.material_shocks.lead_time_multiplier` (#8) climb above `analytical_release.duration` (#9) and `antigen_design.duration` (#10) for `days_to_eua_dossier`.
- **Milestone-specific difference just outside the top ten:** At rank 15,
  `graph.reference_100d_sampled.eua_dossier_ready.duration` (`1.974 d`, `minor`)
  only affects `days_to_eua_dossier`, whereas `platform_selection.duration`
  (`1.556 d`, `minor`) sits at rank 15 for `days_to_first_gmp_lot`.
