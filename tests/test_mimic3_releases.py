"""What MIMIC-III needs beyond a plain table-to-event mapping, over the synthetic release of
``conftest.py``: codes whose zeros MEDS-Extract's type inference would drop, rows flagged as
errors, the >89 date-of-birth shift, and the CareVue release with its empty MetaVision tables.
"""

from datetime import datetime
from pathlib import Path

import polars as pl
import pytest
from conftest import etl_args, read_events, run_command

from MIMIC_III_CareVue_MEDS import RELEASES


def _codes_of(events: pl.DataFrame, prefix: str) -> set[str]:
    return set(events.filter(pl.col("code").str.starts_with(prefix))["code"])


def test_icd9_procedure_codes_keep_their_leading_zeros(
    events: pl.DataFrame, codes: pl.DataFrame
):
    """`0331` and `331` are two procedures; read as integers they would both be `331`."""
    assert _codes_of(events, "PROCEDURE//ICD//") == {
        "PROCEDURE//ICD//9CM//0331",
        "PROCEDURE//ICD//9CM//331",
        "PROCEDURE//ICD//9CM//3601",
        "PROCEDURE//ICD//9CM//9604",
    }
    rows = {r["code"]: r for r in codes.iter_rows(named=True)}
    assert (
        rows["PROCEDURE//ICD//9CM//0331"]["description"]
        == "Synthetic procedure title 0331"
    )
    assert rows["PROCEDURE//ICD//9CM//0331"]["parent_codes"] == ["ICD9Proc//03.31"]
    assert rows["PROCEDURE//ICD//9CM//331"]["parent_codes"] == ["ICD9Proc//33.1"]


def test_icd_codes_missing_from_the_dictionaries_keep_their_parent(codes: pl.DataFrame):
    """MIMIC-III bills ICD-9 codes its own dictionaries do not list (mostly retired codes). They still
    get their dotted parent, and a description that says where the title is."""
    rows = {r["code"]: r for r in codes.iter_rows(named=True)}
    row = rows["DIAGNOSIS//ICD//9CM//2500"]
    assert row["parent_codes"] == ["ICD9CM//250.0"]
    assert row["description"] == (
        "ICD-9-CM diagnosis code 2500, not in MIMIC-III's D_ICD_DIAGNOSES (the title of its ICD9CM "
        "parent comes from suMEDS)"
    )
    row = rows["PROCEDURE//ICD//9CM//3601"]
    assert row["parent_codes"] == ["ICD9Proc//36.01"]
    assert row["description"].startswith(
        "ICD-9-CM procedure code 3601, not in MIMIC-III's D_ICD_PROCEDURES"
    )
    # Codes in the dictionary keep its title.
    assert (
        rows["DIAGNOSIS//ICD//9CM//4280"]["description"]
        == "Synthetic diagnosis title 4280"
    )


def test_padded_codes(events: pl.DataFrame, codes: pl.DataFrame):
    """NDCs, CPT codes and DRG codes are digits only, read as integers; their zeros are restored.
    `drg_type` is padded in the release (`APR `) and stripped."""
    assert _codes_of(events, "CPT//") == {"CPT//00100", "CPT//99291"}
    assert _codes_of(events, "DRG//") == {
        "DRG//MS//291",
        "DRG//HCFA//003",
        "DRG//APR//194",
    }
    parents = dict(codes.select("code", "parent_codes").iter_rows())
    assert parents["DRG//HCFA//003"] == ["CMS-DRG//003"]
    assert parents["DRG//APR//194"] == ["APR-DRG//194"]
    assert parents["CPT//00100"] == ["CPT4//00100"]
    assert parents["MEDICATION//END//Synthetic drug A//PO"] == ["NDC//00006494300"]
    # NDC `0` is "none": no parent.
    assert not parents["MEDICATION//END//Synthetic diluent//IV"]


def test_rows_flagged_as_errors_are_dropped(events: pl.DataFrame):
    """CHARTEVENTS `error` = 1 and OUTPUTEVENTS `iserror` = 1 give no event; CareVue's `stopped`
    status does not drop a row."""
    chart = events.filter(pl.col("code").str.starts_with("ICU_CHART//"))
    assert sorted(chart["numeric_value"].to_list()) == [72.0, 88.0, 120.0]
    output = events.filter(pl.col("code").str.starts_with("SUBJECT_FLUID_OUTPUT//"))
    assert sorted(output["numeric_value"].to_list()) == [250.0, 400.0]


def test_carevue_inputs_are_amount_and_rate_points(events: pl.DataFrame):
    cv = events.filter(pl.col("code").str.contains("^INFUSION//(AMOUNT|RATE)//"))
    got = sorted(zip(cv["code"], cv["numeric_value"], strict=True))
    assert got == [
        ("INFUSION//AMOUNT//800002//ml", 40.0),
        ("INFUSION//AMOUNT//800002//ml", 50.0),
        ("INFUSION//RATE//800002//mcgkgmin", 5.0),
        ("INFUSION//RATE//800002//ml/hr", 25.0),
    ]
    assert set(cv["order_id"]) == {7001, 7002}


def test_birth_over_89_is_kept_as_recorded(events: pl.DataFrame):
    births = events.filter(pl.col("code") == "MEDS_BIRTH")
    assert dict(zip(births["subject_id"], births["time"], strict=True))[4] == datetime(
        1880, 9, 10
    )
    assert births["subject_id"].is_unique().all() and births.height == 4


def test_admission_carries_the_admitting_diagnosis(events: pl.DataFrame):
    adm = events.filter(pl.col("code").str.starts_with("HOSPITAL_ADMISSION//")).sort(
        "subject_id"
    )
    assert adm["text_value"].to_list() == [
        "SYNTHETIC CHEST PAIN",
        "SYNTHETIC SEPSIS",
        None,
        "SYNTHETIC FALL",
    ]


def test_outpatient_labs_without_an_admission_are_kept(events: pl.DataFrame):
    labs = events.filter(
        pl.col("code").str.starts_with("LAB//RESULT//") & pl.col("hadm_id").is_null()
    )
    assert labs.height == 1


def test_demographics_are_not_coalesced(events: pl.DataFrame):
    """Patient 3 has no language, religion or ethnicity recorded: no event, not `//UNK`."""
    p3 = set(events.filter(pl.col("subject_id") == 3)["code"])
    assert not [c for c in p3 if c.split("//")[0] in {"LANGUAGE", "RELIGION", "RACE"}]
    assert "MARITAL_STATUS//WIDOWED" in p3


@pytest.fixture(scope="module")
def carevue_output(tmp_path_factory, carevue_raw_dir: Path) -> Path:
    """The CareVue build as MEDS-DEV runs it: `dataset_key=carevue` and the dataset name set."""
    output_dir = tmp_path_factory.mktemp("mimic3_carevue") / "MEDS_cohort"
    run_command(
        [
            *etl_args(output_dir, carevue_raw_dir),
            "dataset_key=carevue",
            "skip_stages=[sumeds_enrich]",
            f"overrides=['etl_metadata.dataset_name={RELEASES['carevue']}']",
        ]
    )
    return output_dir


def test_carevue_release_builds_with_empty_metavision_tables(
    carevue_output: Path, events: pl.DataFrame
):
    """The CareVue subset's INPUTEVENTS_MV and PROCEDUREEVENTS_MV hold only their header: the ETL
    runs, they give no events, and everything else is as in the full build."""
    import json

    dataset = json.loads((carevue_output / "metadata" / "dataset.json").read_text())
    assert dataset["dataset_name"] == "MIMIC-III-CareVue"
    assert dataset["dataset_version"].startswith("1.4:")
    cv_events = read_events(carevue_output)
    metavision = r"^(INFUSION//(START|END)//|PROCEDURE//(START|END)//|SUBJECT_WEIGHT_AT_INFUSION)"
    assert cv_events.filter(pl.col("code").str.contains(metavision)).height == 0
    key = ["subject_id", "time", "code"]
    expected = (
        events.filter(~pl.col("code").str.contains(metavision)).select(key).sort(key)
    )
    assert cv_events.select(key).sort(key).equals(expected)
