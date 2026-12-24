# MIMIC-III MEDS Extraction ETL

[![tests](https://github.com/rvandewater/MIMIC_III_MEDS/actions/workflows/tests.yaml/badge.svg)](https://github.com/rvandewater/MIMIC_III_MEDS/actions/workflows/tests.yaml)
[![code-quality](https://github.com/rvandewater/MIMIC_III_MEDS/actions/workflows/code-quality-main.yaml/badge.svg)](https://github.com/rvandewater/MIMIC_III_MEDS/actions/workflows/code-quality-main.yaml)
[![pypi](https://img.shields.io/pypi/v/MIMIC-III-MEDS)](https://pypi.org/project/MIMIC-III-MEDS/)
![python](https://img.shields.io/badge/python-%3E%3D3.11.4%2C%20%3C3.14-blue?logo=python&logoColor=white)
[![license](https://img.shields.io/badge/License-MIT-green.svg?labelColor=gray)](https://github.com/rvandewater/MIMIC_III_MEDS#license)
![Static Badge](https://img.shields.io/badge/MEDS-0.4.1-blue)
[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.25602553.svg)](https://doi.org/10.5281/zenodo.25602553)

A [MEDS-Extract](https://github.com/mmcdermott/MEDS_extract) ETL that converts
[MIMIC-III](https://physionet.org/content/mimiciii/1.4/) v1.4 (critical care data from the Beth
Israel Deaconess Medical Center, 2001–2012) to the [MEDS](https://medical-event-data-standard.github.io/)
format. It builds three releases of the same layout with two specs, one per dataset:

| Release                                                                         | Spec and `dataset_key`              | Dataset name in `dataset.json` | Access and licence                                                      |
| ------------------------------------------------------------------------------- | ----------------------------------- | ------------------------------ | ----------------------------------------------------------------------- |
| [MIMIC-III Clinical Database v1.4](https://physionet.org/content/mimiciii/1.4/) | `spec=MIMIC-III`                    | `MIMIC-III`                    | credentialed; PhysioNet Credentialed Health Data License 1.5.0          |
| [CareVue subset v1.4](https://physionet.org/content/mimic3-carevue/1.4/)        | `spec=MIMIC-III-CareVue`            | `MIMIC-III-CareVue`            | credentialed; PhysioNet Credentialed Health Data License 1.5.0          |
| [Demo v1.4](https://physionet.org/content/mimiciii-demo/1.4/)                   | `dataset_key=demo` with either spec | the spec's name                | open (100 patients); Open Data Commons Open Database License (ODbL) 1.0 |

Every build is named after its spec, the demo build included, as the demo builds of MIMIC-IV and
eICU carry their dataset's name: `spec=MIMIC-III dataset_key=demo` is named `MIMIC-III` and
`spec=MIMIC-III-CareVue dataset_key=demo` `MIMIC-III-CareVue`. Both demo builds are the same data.

**The CareVue subset** is the release meant for benchmarking next to MIMIC-IV, and the one
registered in [MEDS-DEV](https://github.com/Medical-Event-Data-Standard/MEDS-DEV). Full MIMIC-III
repeats MIMIC-IV's 2008–2012 admissions under different identifiers and date shifts, which cannot be
linked or removed. The CareVue subset keeps only MIMIC-III patients with an ICU stay charted in
Philips CareVue (2001–2008) and removes every patient with a hospitalization in MIMIC-IV v2.0
(6,636 subjects), so it adds patients that MIMIC-IV does not have. That makes it an out-of-time and
charting-system shift test set for models trained on MIMIC-IV. See [Cohort](#cohort-carevue-subset)
for its biases.

## Usage

```bash
pip install MIMIC-III-MEDS
export DATASET_DOWNLOAD_USERNAME=... # your PhysioNet username
export DATASET_DOWNLOAD_PASSWORD=... # and password

# The CareVue subset, as MEDS-DEV builds it
meds-extract-run spec=MIMIC-III-CareVue output_dir=$OUTPUT_DIR

# Full MIMIC-III v1.4
meds-extract-run spec=MIMIC-III output_dir=$OUTPUT_DIR

# The open demo (no credentials); MEDS-DEV's demo build of MIMIC-III-CareVue uses spec=MIMIC-III-CareVue
meds-extract-run spec=MIMIC-III dataset_key=demo output_dir=$OUTPUT_DIR
```

With the data already on disk, add `do_download=false input_dir=$RAW_DIR` (keep `dataset_key=demo`
for the demo, which stamps the release's version into `dataset.json`). The download fetches
every table except `NOTEEVENTS` (free text, not read) and the MD5 lists, checks each file against the
release's `SHA256SUMS.txt`, resumes after an interruption and skips files that already verify. Point
`download_dest_dir=` at durable storage to reuse a download across output directories.
[`scripts/get_mimic3.sh`](https://github.com/rvandewater/MIMIC_III_MEDS/blob/main/scripts/get_mimic3.sh) runs only the download (`--full`,
`--demo`, `--list`; meant for an HPC login or transfer node).

This one command runs the ETL and then enriches its code metadata with
[suMEDS](https://github.com/rvandewater/suMEDS) (installed with this package): ICD-9 ancestors, OMOP
Gender codes and parents among the dataset's own ICD codes. If it cannot (no internet, say), the ETL
still succeeds, unenriched, and `suMEDS-enrich $OUTPUT_DIR` finishes it later. Add
`skip_stages=[sumeds_enrich]` for the plain ETL. See
[Enriching code metadata with suMEDS](#enriching-code-metadata-with-sumeds).

The output directory holds the MEDS dataset (`data/` and `metadata/`), with the dataset name and
version (`1.4:<ETL version>`) in `metadata/dataset.json`. `dataset.json` lists `hadm_id`,
`icustay_id`, `order_id` and `link_order_id`, the keys back to the raw tables, under
`raw_source_id_columns`, and every other extension column under `other_extension_columns`. It records
no `license` or `description_uri`: they differ between the releases (see the table above), and
MEDS-Extract cannot set them per release.

Intermediate stage outputs are deleted after a successful run (`etl.cleanup_intermediates: true`), so
a finished `$OUTPUT_DIR` holds only `data/`, `metadata/`, `.logs/` and `.meds_extract_run/`. A failed
run keeps them, so the same command resumes where it stopped. Add
`"overrides=['cleanup_intermediates=false']"` to keep them.

## Configuration

The pipeline is one file, [`src/MIMIC_III_MEDS/messy.yaml`](https://github.com/rvandewater/MIMIC_III_MEDS/blob/main/src/MIMIC_III_MEDS/messy.yaml),
registered under the `MEDS_extract.pipelines` entry-point group as `MIMIC-III`. The CareVue subset's
spec, [`messy_carevue.yaml`](https://github.com/rvandewater/MIMIC_III_MEDS/blob/main/src/MIMIC_III_MEDS/messy_carevue.yaml),
registered as `MIMIC-III-CareVue`, is a copy of it with another `dataset` source bucket and dataset
name, written by
[`scripts/make_carevue_spec.py`](https://github.com/rvandewater/MIMIC_III_MEDS/blob/main/scripts/make_carevue_spec.py)
(MEDS-Extract has no way for one spec to extend another). Edit `messy.yaml` and rerun the script; a
test fails while the copy is out of date. The package's only
code is one small pre-stage, `mimic3_text_columns`
([`text_columns_stage.py`](https://github.com/rvandewater/MIMIC_III_MEDS/blob/main/src/MIMIC_III_MEDS/text_columns_stage.py)); see
[ICD-9 procedure codes](#icd-9-procedure-codes).

### Raw data layout

All three releases are MIMIC-III v1.4 exported from PostgreSQL: one file per table at the top of the
release, upper-case file names (`ADMISSIONS.csv.gz`; `.csv` in the demo) and lower-case column names.
The table keys in `messy.yaml` are the file names without extension, and MEDS-Extract matches them
exactly (case included). Point `input_dir` at the directory holding the files, which is what
`meds-extract-download` writes.

The CareVue subset is "formatted identically to MIMIC-III", with every table present.
`INPUTEVENTS_MV` and `PROCEDUREEVENTS_MV` hold no rows ("no patients were admitted using the
MetaVision system"); they are still downloaded, because MEDS-Extract fails on a table the spec reads
and cannot find, and an empty table gives no events.

Tables not read: `NOTEEVENTS` (free text), `CALLOUT` (ICU discharge requests), `DATETIMEEVENTS`
(charted dates, such as a line's insertion date), `MICROBIOLOGYEVENTS`, and the dictionaries
`CAREGIVERS` and `D_CPT` (whose rows are CPT ranges, not codes). MIMIC-IV-MEDS does not read the
MIMIC-IV counterparts of notes, `DATETIMEEVENTS` or `MICROBIOLOGYEVENTS` either.

### Code families

Every code in `metadata/codes.parquet` gets a `description`. Codes for which MIMIC-III records a
standard-vocabulary code get `parent_codes`, named after the OMOP `vocabulary_id` where there is one.
Where MIMIC-III and MIMIC-IV record the same thing, the codes are spelled as
[MIMIC-IV-MEDS](https://github.com/Medical-Event-Data-Standard/MIMIC_IV_MEDS) spells them, so that a
model or task definition carries over.

| Code family                                                                                                  | Source (MIMIC-III table)                                                 | Time                    | Metadata                                                                       |
| ------------------------------------------------------------------------------------------------------------ | ------------------------------------------------------------------------ | ----------------------- | ------------------------------------------------------------------------------ |
| `GENDER//{gender}`                                                                                           | `PATIENTS`                                                               | static                  | `_self`                                                                        |
| `MEDS_BIRTH`                                                                                                 | `PATIENTS.dob`                                                           | `dob`                   | `_self`; see [Birth](#birth)                                                   |
| `MEDS_DEATH`                                                                                                 | `ADMISSIONS.deathtime`, `PATIENTS.dod`                                   | see [Deaths](#deaths)   | `_self`                                                                        |
| `HOSPITAL_ADMISSION//{admission_type}//{admission_location}`                                                 | `ADMISSIONS`; `text_value`: the free-text admitting `diagnosis`          | `admittime`             | `_self`                                                                        |
| `HOSPITAL_DISCHARGE//{discharge_location}`                                                                   | `ADMISSIONS`                                                             | `dischtime`             | `_self`                                                                        |
| `ED_REGISTRATION`, `ED_OUT`                                                                                  | `ADMISSIONS.edregtime`, `edouttime`                                      | themselves              | `_self`                                                                        |
| `INSURANCE//…`, `LANGUAGE//…`, `MARITAL_STATUS//…`, `RELIGION//…`, `RACE//…`                                 | `ADMISSIONS` (`RACE` from `ethnicity`)                                   | `admittime`             | `_self`; see [Demographics](#demographics)                                     |
| `DIAGNOSIS//ICD//9CM//{icd9_code}`                                                                           | `DIAGNOSES_ICD`                                                          | admission's `dischtime` | `D_ICD_DIAGNOSES.long_title`; parent `ICD9CM//<dotted code>`                   |
| `PROCEDURE//ICD//9CM//{icd9_code}`                                                                           | `PROCEDURES_ICD`                                                         | admission's `dischtime` | `D_ICD_PROCEDURES.long_title`; parent `ICD9Proc//<dotted code>`                |
| `DRG//{drg_type}//{drg_code}`                                                                                | `DRGCODES`; `text_value`: the DRG title; `drg_severity`, `drg_mortality` | admission's `dischtime` | `_self`; parent `MS-DRG//…`, `APR-DRG//…` or `CMS-DRG//…` (see [DRG](#drg))    |
| `CPT//{cpt_cd}`                                                                                              | `CPTEVENTS`                                                              | admission's `dischtime` | `_self` (CPT section headers; MIMIC-III ships no CPT titles); parent `CPT4//…` |
| `SERVICE//{curr_service}`                                                                                    | `SERVICES`                                                               | `transfertime`          | `_self`                                                                        |
| `TRANSFER_TO//{eventtype}//{curr_careunit}`                                                                  | `TRANSFERS`                                                              | `intime`                | `_self`; see [Transfers](#transfers)                                           |
| `ICU_ADMISSION//{first_careunit}`, `ICU_DISCHARGE//{last_careunit}`                                          | `ICUSTAYS`                                                               | `intime`, `outtime`     | `_self`                                                                        |
| `LAB//RESULT//{itemid}//{valueuom}`                                                                          | `LABEVENTS`; `valuenum`, `value`                                         | `charttime`             | `D_LABITEMS.label`; parent `LOINC//{loinc_code}` where `D_LABITEMS` has one    |
| `ICU_CHART//{itemid}//{valueuom}`                                                                            | `CHARTEVENTS`; `valuenum`, `value`; rows with `error` = 1 dropped        | `charttime`             | `D_ITEMS.label`                                                                |
| `SUBJECT_FLUID_OUTPUT//{itemid}//{valueuom}`                                                                 | `OUTPUTEVENTS`; `value`; rows with `iserror` = 1 dropped                 | `charttime`             | `D_ITEMS.label`                                                                |
| `INFUSION//AMOUNT//{itemid}//{amountuom}`, `INFUSION//RATE//{itemid}//{rateuom}`                             | `INPUTEVENTS_CV` (CareVue); `amount`, `rate`                             | `charttime`             | `D_ITEMS.label`; see [Inputs](#inputs)                                         |
| `INFUSION//START//{itemid}//{rateuom}`, `INFUSION//END//{itemid}//{amountuom}`, `SUBJECT_WEIGHT_AT_INFUSION` | `INPUTEVENTS_MV` (MetaVision; full release and demo)                     | `starttime`, `endtime`  | `D_ITEMS.label`                                                                |
| `PROCEDURE//START//{itemid}`, `PROCEDURE//END//{itemid}`                                                     | `PROCEDUREEVENTS_MV` (MetaVision; full release and demo)                 | `starttime`, `endtime`  | `D_ITEMS.label`                                                                |
| `MEDICATION//START//{drug}//{route}//{dose_unit_rx}`, `MEDICATION//END//{drug}//{route}`                     | `PRESCRIPTIONS`; start value `dose_val_rx`                               | `startdate`, `enddate`  | `_self`; parent `NDC//{ndc}` (11 digits; `0` means none)                       |

A null code component is `UNK` (`HOSPITAL_DISCHARGE//UNK`), except for the demographics, where a null
gives no event.

**Item ids.** CareVue item ids are below 220000 and MetaVision ones from 220000, the same ids MIMIC-IV
uses for MetaVision. The hospital lab's item ids (`D_LABITEMS`, 50xxx) are shared with MIMIC-IV, so
`LAB//RESULT//50912//mg/dL` means the same in both datasets; the CareVue chart ids
(`ICU_CHART//211//bpm`, heart rate) have no MIMIC-IV counterpart, which is the charting-system shift.

**Units.** Every code that carries a `numeric_value` from a unit column ends in that unit: stripped
of surrounding whitespace, `UNK` where missing or blank. So each code has one unit, which `unit` in
`codes.parquet` holds, written in [UCUM](https://ucum.org/) by suMEDS's `sumeds_normalize_units`
(`mEq/L` becomes `meq/L`, `bpm` becomes `{beats}/min`); the unit as recorded stays in
`unit_source_value`. suMEDS's
[`sumeds_link_unit_siblings`](https://github.com/rvandewater/suMEDS/blob/main/docs/unit_siblings.md)
gives codes that differ only in their unit the code without the unit as a parent, and adds a row for
it, so `LAB//RESULT//50912//mg/dL` and a `…//UNK` sibling share the parent `LAB//RESULT//50912`. With
`link_single_units`, every code ending in a unit gets that stem, so a prescription or MetaVision
infusion start pairs with its end by stem (alignEHR#53); `unknown_unit_prefixes` does the same for the
`MEDICATION` and `INFUSION` codes without a recorded unit (a MetaVision bolus has no rate).

### Birth

`MEDS_BIRTH` is at `PATIENTS.dob`, a real (date-shifted) date of birth. MIMIC-III shifts the date of
birth of patients older than 89 at their first admission a further 300 years back, so their age at
any event computes as about 300 (the median of the hidden ages is 91.4). It is kept as recorded,
rather than replaced by a made-up date: an age above 200 means "over 89". MIMIC-IV-MEDS, whose source
gives only an age, records 91 for them; to match it, cap ages at 91 when computing them.

### Deaths

Each subject gets at most one `MEDS_DEATH`: at the earliest `ADMISSIONS.deathtime` (an in-hospital
death; `PATIENTS` joins it with `cols: {deathtime: min}`), else at `PATIENTS.dod`, the date of death
(midnight), the MIMIC-IV rule. `PATIENTS.dod` merges the hospital record (`dod_hosp`) and the Social
Security death index (`dod_ssn`), so it includes deaths after discharge. `hospital_expire_flag` and
`expire_flag` are not used.

### Demographics

`insurance`, `language`, `marital_status`, `religion` and `ethnicity` are recorded per admission, so
each is its own event, timed at the admission. MIMIC-III's `ethnicity` holds the same categories that
MIMIC-IV (from v2.0) calls `race`, so it is written `RACE//…`, as in MIMIC-IV-MEDS. Nulls are not
coalesced: a missing demographic gives no event rather than a `RACE//UNK` code that would read as an
observed category.

### Event timing

- **Billing codes** (`DIAGNOSIS`, `PROCEDURE//ICD`, `DRG`, `CPT`) have no time of their own and are
    timed at the admission's `dischtime`, when they are known, as in MIMIC-IV-MEDS.
- **Lab results** are at `charttime`, when the specimen was drawn. MIMIC-III has no result time
    (MIMIC-IV-MEDS times `LAB//RESULT` at `storetime`), so a result appears before it was available;
    allow for that in prediction windows.
- **Prescriptions** have dates only: `startdate` and `enddate` parse to midnight, so a start can
    come before the admission it belongs to on the same day.
- `PATIENTS.dod`, for deaths outside the hospital, is a date (midnight).
- Times are shifted per patient into 2100–2200, preserving intervals, day of the week and season.

### ICD-9 procedure codes

MEDS-Extract types every CSV column from all of its values, and it has no way yet to declare a type
([MEDS_extract#143](https://github.com/mmcdermott/MEDS_extract/issues/143)). The ICD-9 procedure
codes are digits only, so `PROCEDURES_ICD.icd9_code` and `D_ICD_PROCEDURES.icd9_code` would be read
as integers and lose their leading zeros. They cannot be padded back: an ICD-9 procedure code has 3
or 4 digits, so `0331` (insertion of a totally implantable vascular access device) and `331`
(thoracoscopic lung biopsy) would both become `331`. In `D_ICD_PROCEDURES`, 3,882 codes collapse to
3,809. The spec's pre-stage `mimic3_text_columns` therefore re-reads those two tables with
`icd9_code` as text (every other column typed as MEDS-Extract would type it) and hands them to the ETL
as parquet, which keeps the types. Diagnosis codes need nothing: their columns hold V and E codes, so
they are read as text anyway.

NDCs (always 11 digits), CPT codes (always 5 characters) and DRG codes (3 digits) are read as integers
too, but their length is fixed, so the spec pads them back (`00006494300`, `00100`, `003`).

### DRG

`DRGCODES.drg_type` is one of three groupers: `MS` (MS-DRG, from October 2007, parent `MS-DRG//…`),
`HCFA` (the CMS DRG grouper that MS-DRG replaced, parent `CMS-DRG//…`) and `APR` (APR-DRG, parent
`APR-DRG//…`). The code keeps `drg_type` as recorded (`DRG//HCFA//003`). The DRG title varies in
spelling across rows of one code, so it is in `text_value`, not the description.

### Inputs

CareVue charts an input at one time, `charttime`, with the amount given since the last charting
(`amount`) and the rate running then (`rate`); it records no start or end. Each row gives up to two
point events, `INFUSION//AMOUNT//{itemid}//{amountuom}` and `INFUSION//RATE//{itemid}//{rateuom}`, and
no event for a missing amount or rate. MetaVision (`INPUTEVENTS_MV`, full release only) records
intervals, which become `INFUSION//START//…` (value: rate) and `INFUSION//END//…` (value: amount) as in
MIMIC-IV-MEDS. All carry `order_id` and `link_order_id`.

### Transfers

MIMIC-III's `TRANSFERS.curr_careunit` names a care unit only for ICU locations (`MICU`, `SICU`, `CCU`,
`CSRU`, `TSICU`, `NICU`, `NWARD`); a ward and the discharge rows have none, so they are
`TRANSFER_TO//transfer//UNK` and `TRANSFER_TO//discharge//UNK`.

### Cohort (CareVue subset)

- **Mortality-biased.** The removed subjects are those with a hospitalization in MIMIC-IV (2008–2019),
    that is, patients who survived to come back. Survivors are therefore under-represented, and death
    and readmission rates are higher than in MIMIC-III as a whole. Compare rates with that in mind.
- **ICD-9 only, CareVue charting only** (no MetaVision tables, no ICD-10).
- **Neonates.** MIMIC-III includes neonatal ICU stays (`NICU`), and so does the subset. Restrict tasks
    to adults by age at admission or by care unit where needed.
- `LABEVENTS` keeps only rows before the discharge of the subject's last CareVue hospitalization.
- No overlap with MIMIC-IV, so it is safe as an out-of-time test set for models trained on MIMIC-IV.

## Enriching code metadata with suMEDS

The ETL writes what MIMIC-III itself records. Links that MIMIC-III does not record, and parents among
its own codes, are added afterwards by [suMEDS](https://github.com/rvandewater/suMEDS). The package
ships the rules, [`src/MIMIC_III_MEDS/sumeds_rules.yaml`](https://github.com/rvandewater/MIMIC_III_MEDS/blob/main/src/MIMIC_III_MEDS/sumeds_rules.yaml),
registered in suMEDS's `sumeds.rules` entry-point group as `MIMIC-III`, so `--rules MIMIC-III` works
for any suMEDS command. The spec runs them as its last stage. The ontology packs come from suMEDS's
versioned ontology data (sumeds-ontologies), fetched from GitHub on first use and cached.

The rules (MIMIC-IV-MEDS's ICD-9 rules) add:

- **ICD-9 diagnoses and procedures**: the dotted code is validated against the ICD-9-CM or ICD9Proc
    pack and gives `vocabulary_id`, `concept_code` and every pack ancestor, after the ETL's own parent
    (`DIAGNOSIS//ICD//9CM//4280` gets `ICD9CM//428.0`, `ICD9CM//428`).
- **Gender**: `GENDER//F` and `GENDER//M` get the OMOP Gender codes `Gender//F` and `Gender//M`.
- **Parents among the dataset's ICD codes**: an ICD code of the dataset becomes the parent of another
    when it is its nearest pack ancestor present (`DIAGNOSIS//ICD//9CM//4280` gets
    `DIAGNOSIS//ICD//9CM//428` when both occur).

suMEDS names every parent a pack knows in `parent_names` (including the ETL's `LOINC//…` parents) and
never removes or rewrites the ETL's parents or descriptions.

`metadata/dataset.json` says whether a build is enriched: `sumeds_enrichment.enriched` is `true` (with
the rules and coverage) or `false` (with the error and the `retry` command). Enrichment soft-fails:
without internet the ETL still succeeds with `codes.parquet` as MEDS-Extract writes it. The warning is
in `$OUTPUT_DIR/.logs/pipeline.log`. Finish it later:

```bash
suMEDS-enrich $OUTPUT_DIR
# Air-gapped: from a copy of the sumeds-ontologies packs directory
suMEDS-enrich $OUTPUT_DIR --ontology-source /path/to/sumeds-ontologies/ontologies --offline
```

On a cluster whose compute nodes have no internet, fill a shared cache from a login node first:

```bash
export XDG_CACHE_HOME=/shared/project/cache
suMEDS-enrich --prefetch --rules MIMIC-III   # on the login node
meds-extract-run spec=MIMIC-III-CareVue output_dir=$OUTPUT_DIR "overrides=['++stage_cfg.offline=true']"
```

The stage takes the `suMEDS-enrich` options as `"overrides=['++stage_cfg.<option>=...']"` (for
example `strict=true` to make a failed enrichment fail the run).

## Summary statistics

`tests/regression/<kind>_summary_stats.json` are
[meds_summary_stats](https://github.com/Medical-Event-Data-Standard/meds_summary_stats) fingerprints of
the MEDS datasets this ETL builds: counts, digests of the code vocabulary, value and time
distributions, code-metadata coverage, splits and schema. They name no code and report no cell of fewer
than 20 subjects and no minimum or maximum, which is what makes them safe to publish. Kinds: `demo`
(`spec=MIMIC-III dataset_key=demo`, rebuilt and compared in CI), `carevue` (`spec=MIMIC-III-CareVue`)
and `full` (`spec=MIMIC-III`) (both credentialed; regenerated by whoever changes the ETL). The `demo` and `carevue` baselines are committed (`carevue` from a 0.0.1 build of the CareVue
subset); there is no `full` baseline yet. The
[Datasets page](https://medical-event-data-standard.github.io/datasets) of the MEDS website charts the
committed baselines.

```bash
scripts/summary_stats.sh carevue --input-dir $CAREVUE_RAW_DIR   # build with this checkout, then update
scripts/summary_stats.sh carevue --meds-dir $MEDS_OUTPUT_DIR    # or summarize an existing build
scripts/summary_stats.sh demo                                   # downloads the demo
```

Each prints how the statistics changed against the committed baseline before overwriting it. Add
`--compare` to check a build without writing; it exits 1 when
[`tests/regression/policy.yaml`](https://github.com/rvandewater/MIMIC_III_MEDS/blob/main/tests/regression/policy.yaml) flags an error. The
[Summary stats workflow](https://github.com/rvandewater/MIMIC_III_MEDS/blob/main/.github/workflows/summary-stats.yaml) warns when a pull request changes
`src/` without regenerating the credentialed baselines.

## Citation

If you use this package, cite this software and the MIMIC-III release you built with it.

**This ETL.** Every GitHub release of this repository is archived on [Zenodo](https://zenodo.org/); the DOI
[10.5281/zenodo.25602553](https://doi.org/10.5281/zenodo.25602553) covers all versions and always resolves to the
latest one. GitHub's *Cite this repository* button reads [`CITATION.cff`](https://github.com/rvandewater/MIMIC_III_MEDS/blob/main/CITATION.cff).

```bibtex
@software{vandewater2026mimiciiimeds,
  author = {van de Water, Robin},
  title = {{MIMIC-III-MEDS}: a {MEDS-Extract} {ETL} for {MIMIC-III}},
  year = {2026},
  publisher = {Zenodo},
  doi = {10.5281/zenodo.25602553},
  url = {https://doi.org/10.5281/zenodo.25602553}
}
```

**The dataset**, as its PhysioNet page asks. Cite the release you built (the full database, the
[CareVue subset](https://physionet.org/content/mimic3-carevue/1.4/), whose page also asks you to cite the full
database as its parent, or the [demo](https://physionet.org/content/mimiciii-demo/1.4/)), the original publication
and PhysioNet's standard citation:

- Johnson, A., Pollard, T., & Mark, R. (2016). MIMIC-III Clinical Database (version 1.4). PhysioNet. RRID:SCR_007345. <https://doi.org/10.13026/C2XW26>
- Johnson, A., Pollard, T., & Mark, R. (2022). MIMIC-III Clinical Database CareVue subset (version 1.4). PhysioNet. RRID:SCR_007345. <https://doi.org/10.13026/8a4q-w170>
- Johnson, A., Pollard, T., & Mark, R. (2019). MIMIC-III Clinical Database Demo (version 1.4). PhysioNet. RRID:SCR_007345. <https://doi.org/10.13026/C2HM2Q>
- Johnson, A. E. W., Pollard, T. J., Shen, L., Lehman, L. H., Feng, M., Ghassemi, M., Moody, B., Szolovits, P., Celi, L. A., & Mark, R. G. (2016). MIMIC-III, a freely accessible critical care database. Scientific Data, 3, 160035. <https://doi.org/10.1038/sdata.2016.35>
- Pollard, T., Moody, B. E., Lehman, L., Gow, B., Fernandes, C., Xie, C., Johnson, A., Mark, R. G., & Heldt, T. (2026). PhysioNet as a global platform for biomedical research. Nature Health, 1(8), 792–795. <https://doi.org/10.1038/s44360-026-00096-z>

```bibtex
@misc{PhysioNet-mimic3-carevue-1.4,
  author = {Johnson, Alistair and Pollard, Tom and Mark, Roger},
  title = {{MIMIC-III Clinical Database CareVue subset}},
  publisher = {PhysioNet},
  year = {2022},
  note = {Version 1.4},
  doi = {10.13026/8a4q-w170},
  url = {https://doi.org/10.13026/8a4q-w170}
}

@misc{PhysioNet-mimiciii-1.4,
  author = {Johnson, Alistair and Pollard, Tom and Mark, Roger},
  title = {{MIMIC-III Clinical Database}},
  publisher = {PhysioNet},
  year = {2016},
  note = {Version 1.4},
  doi = {10.13026/C2XW26},
  url = {https://doi.org/10.13026/C2XW26}
}

@misc{PhysioNet-mimiciii-demo-1.4,
  author = {Johnson, Alistair and Pollard, Tom and Mark, Roger},
  title = {{MIMIC-III Clinical Database Demo}},
  publisher = {PhysioNet},
  year = {2019},
  note = {Version 1.4},
  doi = {10.13026/C2HM2Q},
  url = {https://doi.org/10.13026/C2HM2Q}
}

@article{johnson2016mimic,
  title = {{MIMIC-III}, a freely accessible critical care database},
  author = {Johnson, Alistair E. W. and Pollard, Tom J. and Shen, Lu and Lehman, Li-wei H. and Feng, Mengling and Ghassemi, Mohammad and Moody, Benjamin and Szolovits, Peter and Celi, Leo Anthony and Mark, Roger G.},
  journal = {Scientific Data},
  volume = {3},
  pages = {160035},
  year = {2016},
  doi = {10.1038/sdata.2016.35}
}

@article{pollard2026physionet,
  author = {Pollard, Tom and Moody, Benjamin and Lehman, Li-wei and Gow, Brian and Fernandes, Chrystinne and Xie, Chen and Johnson, Alistair and Mark, Roger and Heldt, Thomas},
  title = {{PhysioNet} as a global platform for biomedical research},
  journal = {Nature Health},
  volume = {1},
  number = {8},
  pages = {792--795},
  year = {2026},
  doi = {10.1038/s44360-026-00096-z}
}
```

For citing MEDS in general:

```bibtex
@article{mcdermott2026meds,
  title={MEDS—An Emerging Data Standard and Ecosystem for Health AI Research},
  author={McDermott, Matthew BA and Steinberg, Ethan and Fries, Jason A and van de Water, Robin P and Pang, Chao and Rockenschaub, Patrick and Renc, Pawel and Oh, Jungwoo and Stankevi{\v{c}}i{\=u}t{\.e}, Kamil{\.e} and Xu, Justin and others},
  journal={NEJM AI},
  volume={3},
  number={6},
  pages={AIra2501253},
  year={2026},
  publisher={Massachusetts Medical Society}
}
```

## License

MIT for this code. The data keep the licence of their PhysioNet release (see the table above).
