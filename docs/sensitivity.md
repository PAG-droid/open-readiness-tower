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

## Does the ranking hold across seeds?

The tables above are one seed. The same analysis was rerun at commit `24c982f`
with base seeds 11, 13, 17 and 23 (`--arm arm_4_nodes.json --n 56`, both
milestones). Seed 7 still reproduces the tables above exactly. Each cell gives
the rank / swing in days for `days_to_first_gmp_lot`.

| Parameter | Seed 7 | Seed 11 | Seed 13 | Seed 17 | Seed 23 |
| --- | --- | --- | --- | --- | --- |
| `archetype.regional_mrna_dcvm.capability.tech_transfer_speed` | 1 / 22.3 | 1 / 26.6 | 1 / 25.1 | 1 / 21.0 | 1 / 21.8 |
| `archetype.established_dcvm_highvolume.capability.tech_transfer_speed` | 2 / 12.4 | 3 / 6.4 | 4 / 7.9 | 2 / 18.5 | 3 / 7.9 |
| `graph.reference_100d_sampled.ctm_manufacture.duration` | 3 / 8.0 | 2 / 8.9 | 2 / 10.3 | 3 / 7.2 | 2 / 9.8 |
| `graph.reference_100d_sampled.process_setup.duration` | 4 / 6.9 | 5 / 5.0 | 5 / 6.1 | 7 / 5.7 | 4 / 6.8 |
| `axes.sequence_available_day` | 5 / 6.0 | 4 / 6.0 | 6 / 5.9 | 6 / 6.0 | 5 / 6.0 |
| `archetype.regional_mrna_dcvm.capability.platform_fit.MRNA` | 6 / 5.6 | 11 / 2.0 | 14 / 0.5 | 15 / 0.3 | 14 / 0.4 |
| `graph.reference_100d_sampled.antigen_design.duration` | 7 / 4.5 | 8 / 3.3 | 8 / 3.5 | 12 / 3.6 | 7 / 3.3 |
| `graph.reference_100d_sampled.gmp_lot_released.duration` | 8 / 4.0 | 9 / 2.3 | 9 / 2.3 | 10 / 4.1 | 8 / 2.6 |
| `graph.reference_100d_sampled.analytical_release.duration` | 9 / 3.9 | 7 / 3.9 | 7 / 3.9 | 11 / 3.9 | 6 / 3.9 |
| `axes.material_shocks.lead_time_multiplier` | 10 / 3.9 | 13 / 0.8 | 3 / 8.5 | 5 / 6.6 | 13 / 0.4 |
| `axes.network.offline_count` | 11 / 3.5 | 6 / 4.5 | 10 / 1.6 | 4 / 6.7 | 9 / 2.4 |

The baseline p50 for the first GMP lot is 75.6 to 83.3 days across the five
seeds (81.7 on seed 7); for the EUA dossier, 81.5 to 89.5 days (87.0 on seed 7).

What holds on every seed, for both milestones:

- **Regional mRNA tech-transfer speed is first,** with an 18 to 27 day swing.
  It is the parameter to calibrate first, as the calibration contract already
  proposes.
- **Four more parameters stay in the top seven on every seed:** high-volume
  DCVM tech-transfer speed, clinical trial material manufacture, process
  set-up and the sequence-available day.

What does not hold:

- **The rest of the top ten.** Only 6 of the 14 parameters that reach a top
  ten on some seed are in it on every seed. The seed-7 rank 6,
  `regional_mrna_dcvm.platform_fit.MRNA` (5.6 d), falls to ranks 11 to 15
  (0.3 to 2.0 d) on the other seeds. The material-shock lead-time multiplier
  moves between rank 3 and rank 13 (0.4 to 8.6 d), and the number of offline
  nodes between rank 4 and 11. These depend on which shocks a seed happens to
  draw.
- **The number of flagged parameters.** The count flagged
  `drives_low_confidence` (swing of at least 2 days) is 8 to 14, depending on
  the seed and milestone.

So the comparison between milestones below holds for seed 7. The broader
reading holds on every seed: both milestones are dominated by tech-transfer
speed. The exact top-ten set and its order should not be read as stable.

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
