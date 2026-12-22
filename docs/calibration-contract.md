# Calibration data contract

Version **0.1.0**. Status: a public, testable specification with a synthetic
backtest harness. **No real calibration data exists in this repository**, and
every entry of the simulation register is `uncalibrated`.

This answers design Part VI §7.2–7.4 ("how much calibration is enough?") in
concrete terms: what a pilot partner would share, what the register needs
before it may call a parameter calibrated, and how a fit is checked before it
is trusted.

| Part | Where |
| --- | --- |
| This document | `docs/calibration-contract.md` |
| Payload models (Pydantic v2) | `simulation/calibration/contract.py` |
| Register workflow | `simulation/register/check.py` (`calibrate`, `--calibrate`, `--write`) |
| Backtest harness and CLI | `simulation/calibration/backtest.py` |
| Synthetic backtest cases | `simulation/fixtures/calibration/backtest_cases.json` |
| Tests | `simulation/tests/test_calibration.py` |

## What a partner would share: a summary set

A `CalibrationSummarySet` is an attested **summary** of one defined process at
one site over one period. It never carries raw records.

| Field | Meaning |
| --- | --- |
| `kind`, `contract_version` | `calibration_summary_set`, `MAJOR.MINOR.PATCH`. |
| `set_id` | The set's id, cited by calibration records. |
| `site_id` | The attesting site (a pseudonymous id; synthetic here). |
| `provenance` | `synthetic` (generated here) or `partner_attested` (reserved for the private track; never emitted in this repository). |
| `rests_on_synthetic_nodes` | `true` exactly when provenance is `synthetic`. |
| `process` | The defined process: `process_id`, `description`, `start_event`, `end_event` and `unit` (`days`, `ratio_to_reference`, `count` or `fraction`), so two sites summarise the same thing. |
| `period` | `start` and `end` dates of the observations covered. |
| `sample_size` | Number of observations summarised; at least **5** (small-cell suppression). |
| `statistics` | `mean`, `sd` (n − 1) and `quantiles` keyed `p10`, `p25`, `p50`, `p75`, `p90` (`p50` required, non-decreasing). No minimum or maximum: the extremes of a small sample identify single records. |
| `maps_to` | The register parameter ids the summary informs, e.g. `archetype.regional_mrna_dcvm.capability.tech_transfer_speed` or `graph.reference_100d_sampled.ctm_manufacture.duration`. `relation: direct` means the summarised quantity is a sample of the parameter itself, in the process unit. |
| `attestation` | `attested_by` (must be the site), `attested_at` (explicit offset, not before the period ends), `method_note`, and an Ed25519 `signature`. |

The model is closed: an `observations` list, a `min`, a `max` or any other
unknown field is a schema violation, as are a sample under five, quantiles out
of order, or an attestation by another site.

### How it relates to the partner connector contract

Summary sets would reach the control layer through a partner connector
([connector contract](connector-contract.md)), signed like attestations
(PR #84): the site signs the canonical set without its signature field, with
the key it had active at `attested_at`, under the same domain-separated
canonical form, and the control layer verifies it against its key registry
(`verify_signature`). The harness signs every synthetic set with the
synthetic site key and refuses to fit on a set that does not verify.

The connector contract 0.2.0 does **not** yet expose a calibration tool. A
later minor version could add one read-only tool (for example
`get_calibration_summaries`) returning signed summary sets; it would still
answer `never_shared` for raw records and process parameters. That tool, real
partner keys and the data-sharing terms behind a pilot belong to the private,
gated track.

## What the register needs: a calibration record

A register entry may say `calibrated_against_pilot` only with a
`calibration_record`:

| Field | Meaning |
| --- | --- |
| `parameter_id` | Must equal the entry's id. |
| `provenance` | `synthetic` or `partner_attested`. |
| `summary_sets` | The fit sets, each as `{set_id, sha256}` of the canonical set. |
| `method` | `quantile_matching` or `method_of_moments`. |
| `calibrated_on` | The date of the fit. |
| `fitted_distribution` | A real distribution family (never `pinned`). |
| `value_before`, `value_after` | The parameter value before and after; `value_after` must carry the fitted distribution, and its SHA-256 must equal the entry's `value_sha256`. |
| `backtest` | `held_out_sets` (disjoint from the fit sets), `band_relative`, `statistics_checked`, and `passed`, which must be `true`. |

Rules, enforced by `RegisterEntry` and tested:

1. **No record, no calibration.** `calibrated_against_pilot` without a valid
   record does not load. A record on any other status does not load either.
   (`expert_reviewed` still needs only a `calibration_reference`; it is not a
   calibration against data.)
2. **The record must describe the current value.** `check.py --calibrate
   RECORD.json` applies a record only when the fixture already holds
   `value_after` and the register is current for it. The order is: change the
   fixture to the fitted value, `--write` (which registers it as
   `uncalibrated`), then `--calibrate`.
3. **A changed value resets it.** `--write` resets any changed entry to
   `uncalibrated` and drops its record (the existing rule).
4. **A removed or edited record resets it.** A plain check refuses to load a
   register whose calibration no longer validates; `--write` reverts such an
   entry to `uncalibrated` and names it.
5. Uncalibrated entries serialise exactly as before, so the committed register
   and its digest are unchanged.

### What calibration changes in reports

The sensitivity analysis flags a parameter `drives_low_confidence` when it
moves the p50 by at least the influence threshold and is **not**
`calibrated_against_pilot`. Output confidence is `low` while any such driver
remains, and becomes `influential_parameters_calibrated` only when every
influential parameter is calibrated against pilot summaries. The drivers, in
tornado order, are the calibration priority. The Monte-Carlo runner's
per-metric flag is stricter and unchanged: low while any parameter it uses is
uncalibrated.

## How a fit is checked: the backtest harness

```bash
python simulation/calibration/backtest.py
python simulation/calibration/backtest.py --out artifacts/calibration/backtest.json --records-dir artifacts/calibration/records
```

For each synthetic case:

1. **Generate.** Observations are drawn from a hidden truth on named random
   streams and reduced at once to a signed summary set per period (two fit
   periods, two held-out periods, 120 observations each). The draws are never
   kept.
2. **Fit** the parameter's *registered* family to the pooled fit summaries
   (exact pooled mean and sd; sample-size-weighted quantiles):
   lognormal by quantile matching (`mu = ln p50`,
   `sigma = (ln p90 − ln p10) / (2 z0.9)`); beta by method of moments;
   poisson `lambda = mean`; geometric `p = 1 / (1 + mean)`; uniform
   `mean ± √3 sd`. Triangular has no method yet and is refused, not guessed.
3. **Backtest without refitting.** The fitted distribution is sampled as the
   simulator samples it (20 000 draws on a named stream), and its mean, P10,
   P50 and P90 are compared with each held-out set. A statistic passes within
   ±15 % of the held-out value; a case passes when every check passes. The
   band is a demonstration choice, not a validated acceptance criterion.

A passing case emits a calibration record the register would accept; a
failing case emits none. The report is deterministic (byte-identical for the
same fixture) and labelled `SYNTHETIC / ILLUSTRATIVE / provenance: simulated`.

### Synthetic results

| Case | Parameter | Hidden truth | Fit | Held-out | Verdict |
| --- | --- | --- | --- | --- | --- |
| `pass_lognormal_regional` | `archetype.regional_mrna_dcvm.capability.tech_transfer_speed` (registered lognormal μ 0, σ 0.3) | lognormal μ 0.15, σ 0.25 | lognormal μ 0.1519, σ 0.2503 | 8/8 in band (largest error 5 %) | pass |
| `fail_misspecified_family_established` | `archetype.established_dcvm_highvolume.capability.tech_transfer_speed` | 75 % lognormal μ −0.1, σ 0.12; 25 % lognormal μ 1.0, σ 0.15 (bimodal) | lognormal μ −0.033, σ 0.4979 | 3/8 in band: P10 about 35 % low, P90 about 30 % low | fail |

The second case shows why a held-out check matters: a lognormal fitted to a
bimodal truth matches the median, but no lognormal can reproduce both tails,
so it is refused and the parameter stays uncalibrated until its family is
revisited.

### Which parameter to calibrate first

The harness runs the one-at-a-time sensitivity (arm `arm_4_nodes`, seed 7,
28 replicates) over the cases' parameters. Both drive low confidence on days
to first GMP lot, regional first (p50 swing about 19.5 d) and established
second (about 15.0 d), matching the full tornado in
[sensitivity](sensitivity.md). Calibrate in that order. Even with the passing
case calibrated, output confidence stays `low`, because the second driver
failed its backtest; the report says so. (That line changes calibration
status only; the sensitivity must be rerun once fixtures hold fitted values.)

## What this shows, and what it does not

It shows:

- the exact shape of a calibration payload, and that raw records, extremes and
  tiny samples are refused by construction;
- that the register cannot call a parameter calibrated without a record tied
  to its current value and a passing held-out backtest, and that any change
  reverts it;
- that a simple fit recovers a correctly specified synthetic truth and that
  the held-out check catches a misspecified family;
- how the sensitivity ranking orders calibration work and when confidence can
  stop being low.

It does not show:

- that any registered value is right: nothing has been calibrated, and the
  default register stays all `uncalibrated`;
- anything about real sites, processes or partners: every hidden truth is
  invented, and 120 observations per half-year is far more than a real pilot
  would produce for a process such as tech transfer. With realistic sample
  sizes the band must widen or periods be pooled, which is itself the
  "how much is enough" trade-off;
- end-to-end validation: the backtest checks a parameter's marginal
  distribution as the simulator samples it, not a milestone of the network
  model (design §7.3 item 1, retrospective validation, is not implemented);
- that a signature makes a summary true (see the connector contract);
- fitting for triangular durations, multi-parameter joint calibration, or
  correlated parameters.
