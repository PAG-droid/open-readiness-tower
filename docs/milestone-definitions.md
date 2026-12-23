# What "Day 0" and "day 100" mean in this model

> SYNTHETIC / ILLUSTRATIVE. This note explains how to read the model's
> milestones next to the public 100 Days Mission definitions. It changes no
> code and no default.

The model reports how many simulated days pass before certain milestones, and
what share of runs reach them within 100 days. Public 100 Days Mission
documents also count to day 100, but from a different Day 0 and to a
different finish line. Comparing the two without the definitions below
overstates or understates the gap.

## The model's clock and milestones

| Term | Meaning in the model | Where it is defined |
|---|---|---|
| **Day 0** | The start of the simulated response clock. A scenario may carry a warning signal *before* Day 0, and the sequence becomes available on a sampled day *after* it (`pathogen.sequence_available_day`); sequence-gated work cannot start earlier. Day 0 is a modelling origin, not a specific real-world declaration. | `simulation/scenarios/generator.py`, `docs/architecture.md` (network model) |
| **First GMP lot** (`days_to_first_gmp_lot`) | The day the first GMP lot is released (`gmp_lot_released`) by the drug-substance site bound to the programme, after process set-up and the fit-at-scale check at that site and an available fill-finish node. Set-up at the bound site is scaled by the site's tech-transfer speed, so this is the first lot after transferring the process to a manufacturing partner. | `simulation/fixtures/activity_graphs/reference_100d.json` (`milestones`) |
| **EUA dossier ready** (`days_to_eua_dossier`) | The day the emergency-use dossier is ready to file (`eua_dossier_ready`). It depends on the first GMP lot, so anything that delays the lot delays the dossier. It is not an authorisation. | same graph |
| **Authorisation** (`days_to_authorisation`, opt-in) | Dossier ready plus the review time of the authorising pathway (independent first review, or reliance on a reference decision). Only with `run_mc.py --authorisation-step`. | `simulation/twin/authorisation.py`, [literature priors](literature-priors.md) |
| **Site licensure and first supply lot** (`days_to_site_licensure`, `days_to_first_supply_lot`, opt-in) | The bound site's approval as a producer (a sampled time after process set-up), and the first lot released for supply: the later of the first GMP lot and that approval. Only with `run_mc.py --site-licensure-step`; the first GMP lot itself is unchanged. | `simulation/twin/site_licensure.py`, [literature priors](literature-priors.md#the-site-licensure-step) |
| **Share within 100 days** | The weighted share of runs reaching a milestone on or before day 100 of the model's clock. | `simulation/monte_carlo/run_mc.py` |

A second-site transfer (`tech_transfer_second_site`) also exists in the graph,
but no reported milestone depends on it.

## The 100 Days Mission definitions

| Source | Day 0 | Day 100 target |
|---|---|---|
| International Pandemic Preparedness Secretariat (IPPS), implementation report 2023 (Fig. 2) | "For the purposes of the 100DM, Day Zero is defined as the WHO's declaration of a PHEIC." | "a first suite of safe and effective DTVs with EUL approval ready to be produced at scale". Regional scale-up "through technology transfer" is placed in the phase **after** day 100. |
| IPPS, implementation report 2026 (p. 15) | "the identification of a Public Health threat" | vaccines "receiving emergency use authorisation and prepared for production at scale" |
| CEPI (2022), *Delivering pandemic vaccines in 100 days* (p. 3, p. 35) | "recognition of a pandemic pathogen" | an "aspirational goal": "ready for initial authorisation and manufacturing at scale"; its own analysis puts availability at "within 100 days to more than 300 days" |

These are targets, not measured performance. IPPS calls the mission "not a
target; it's a call for a paradigm shift" (2023 report, p. 15).

## How to compare them

- **The model's first-GMP-lot milestone is stricter than the IPPS target on
  manufacturing and looser on regulation.** IPPS asks for authorisation and
  readiness to produce at scale by day 100, and puts transfer-based scale-up
  after it. The model asks for a first GMP lot at a partner site, which
  requires a completed transfer, but does not require authorisation unless
  the opt-in authorisation step is on.
- **The closest model counterpart to the IPPS day-100 target is the opt-in
  authorisation milestone**, read together with the first GMP lot (readiness
  to produce). Under the defaults, about one run in five is authorised by
  day 120, so the model is far from the IPPS target even on its own
  optimistic assumptions.
- **Day 0 differs.** IPPS counts from a declaration; CEPI from recognition of
  the pathogen; the model from the start of its response clock, with the
  sequence available on a sampled later day. A declaration usually comes
  after recognition, so the same real response would show *more* days on the
  CEPI clock than on the IPPS clock. The model's Day 0 should be read as
  "the response starts", closer to CEPI's recognition than to a declaration;
  treat comparisons as approximate.
- **The default tech-transfer speed is an aspiration.** No 100 Days Mission
  document commits to a transfer duration; the opt-in `pandemic_observed`
  assumption set ([literature priors](literature-priors.md)) shows how the
  answer moves under transfer speeds reported for the 2020-2022 pandemic
  response.

## Sources

- International Pandemic Preparedness Secretariat. (2024). *100 Days Mission
  implementation report 2023* (24 January 2024).
  https://medicinespatentpool.org/uploads/2024/01/100-Days-Mission-Annual-Report_IPP.pdf
- International Pandemic Preparedness Secretariat. (2026). *100 Days Mission
  implementation report: Progress in 2025 & priorities for 2026* (27 January
  2026). https://anrs.fr/wp-content/uploads/2026/01/ipps-implementation-report-2026-v6-web.pdf
- CEPI. (2022). *Delivering pandemic vaccines in 100 days: What will it
  take?* https://static.cepi.net/downloads/2024-02/CEPI-100-Days-Report-Digital-Version_29-11-22.pdf

Quotations are copied from the documents at the pages given. Nothing here
calibrates the model or represents the view of any organisation.
