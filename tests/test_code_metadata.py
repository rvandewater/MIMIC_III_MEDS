"""Code metadata: every code family is described, and vocabulary links stay out of the ETL.

The config tests need no data. ``test_built_codes_metadata`` checks a finished extraction and runs
only when ``MIMIC_III_MEDS_OUTPUT_DIR`` points at one (the synthetic-ETL workflow sets it).
"""

import os
import re
from pathlib import Path

import polars as pl
import pyarrow.parquet as pq
import pytest
import yaml
from meds import CodeMetadataSchema

from MIMIC_III_CareVue_MEDS import MESSY_CFG


@pytest.fixture(scope="module")
def raw_cfg() -> dict:
    return yaml.safe_load(Path(str(MESSY_CFG)).read_text())


def _events(raw_cfg: dict):
    for table, body in raw_cfg.items():
        if table in ("sources", "etl", "_defaults"):
            continue
        for name, event in body.items():
            if not name.startswith("_"):
                yield table, name, event


def _family(code: str) -> str:
    """The constant part of a code expression: the f-string prefix, or the literal it emits."""
    code = code.strip()
    if m := re.match(r"""f?["']([A-Z_]+)""", code):
        return m.group(1)
    return code


def test_every_code_family_is_described(raw_cfg: dict):
    """Each family the config emits is described by at least one event's metadata block."""
    families, described = set(), set()
    for _table, _name, event in _events(raw_cfg):
        family = _family(str(event["code"]))
        families.add(family)
        if any("description" in block for block in event.get("_metadata", {}).values()):
            described.add(family)
    assert {
        "MEDICATION",
        "LAB",
        "ICU_CHART",
        "INFUSION",
        "MEDS_BIRTH",
        "MEDS_DEATH",
        "ED_OUT",
    } <= families
    assert families == described, (
        f"undescribed code families: {sorted(families - described)}"
    )


def test_lab_codes_get_loinc_parents_from_d_labitems(raw_cfg: dict):
    """MIMIC-III's lab dictionary carries the LOINC code itself, so the ETL writes the parent (the
    MetaVision and CareVue chart dictionary, D_ITEMS, has none: descriptions only)."""
    block = raw_cfg["LABEVENTS"]["lab"]["_metadata"]["D_LABITEMS"]
    assert block["description"] == "$label"
    assert block["parent_codes"] == 'f"LOINC//{$loinc_code}"'
    chart = raw_cfg["CHARTEVENTS"]["event"]["_metadata"]["D_ITEMS"]
    assert chart == {"itemid": "$itemid", "description": "$label"}


@pytest.mark.skipif(
    "MIMIC_III_MEDS_OUTPUT_DIR" not in os.environ,
    reason="no finished extraction to check",
)
def test_built_codes_metadata():
    """A finished extraction is valid MEDS code metadata with every code described.

    The one exception is by design: the row of a unit-sibling stem has no description when its
    siblings share none, even without their unit (suMEDS's `sumeds_link_unit_siblings`). That does
    not happen in the real release, but MESSY-synth gives one item id several labels, so the
    synthetic build has such stems. Each undescribed code must be one of them: a code that another
    code, itself followed by `//<unit>`, lists as its parent.

    Failure messages report counts only, never codes, so this is safe to run on a credentialed build.
    """
    codes_fp = (
        Path(os.environ["MIMIC_III_MEDS_OUTPUT_DIR"]) / "metadata" / "codes.parquet"
    )
    table = pq.read_table(codes_fp)
    CodeMetadataSchema.validate(table)
    df = table.to_pydict()
    assert df["code"], "codes.parquet is empty"
    undescribed = {
        c for c, d in zip(df["code"], df["description"], strict=True) if not d
    }
    stems = {
        parent
        for code, parents in zip(df["code"], df["parent_codes"], strict=True)
        for parent in parents or ()
        if code.startswith(f"{parent}//") and "//" not in code[len(parent) + 2 :]
    }
    stems_without_description = undescribed & stems
    n_undescribed = len(undescribed - stems_without_description)
    assert n_undescribed == 0, (
        f"{n_undescribed} of {len(df['code'])} codes have no description "
        f"(not counting {len(undescribed & stems_without_description)} unit-sibling stems whose "
        "siblings share no description)"
    )
    # `<vocabulary>/<code>` (vocabularies such as `MS-DRG` have a hyphen); the vocabulary is not pinned, since synthetic data feeds it arbitrary values.
    # The other parents are in-dataset: the code without the unit, of codes that differ only in
    # their unit (test_unit_siblings_get_their_stem_as_parent_and_row).
    in_dataset = set(df["code"])
    n_malformed = sum(
        not re.fullmatch(r"[\w-]+/\S+", p) and p not in in_dataset
        for ps in df["parent_codes"]
        if ps
        for p in ps
    )
    assert n_malformed == 0, (
        f"{n_malformed} parent codes are not of the form <vocabulary>/<code>"
    )


def test_numeric_codes_carry_their_recorded_unit(codes):
    """Codes that end in a unit get a `unit` column with the unit as recorded, written in UCUM.

    The unit as recorded is also the code's last segment, so it is one value per code; a code whose
    unit is null (`//UNK`) gets no unit. MEDS-Extract writes it as one string per code; suMEDS's
    `sumeds_normalize_units` then writes it in UCUM and keeps the spelling as recorded in
    `unit_source_value`. The code keeps its name.
    """
    assert codes.schema["unit"] == pl.String
    units = dict(codes.select("code", "unit").iter_rows())
    recorded = dict(codes.select("code", "unit_source_value").iter_rows())
    # code -> (unit in UCUM, unit as recorded)
    expected = {
        "LAB//RESULT//900001//mg/dL": ("mg/dL", "mg/dL"),  # LABEVENTS
        "LAB//RESULT//900002//mEq/L": ("meq/L", "mEq/L"),
        "ICU_CHART//800001//bpm": ("{beats}/min", "bpm"),  # CHARTEVENTS (CareVue)
        "ICU_CHART//800010//bpm": ("{beats}/min", "bpm"),  # CHARTEVENTS (MetaVision)
        "SUBJECT_FLUID_OUTPUT//800003//ml": ("mL", "ml"),  # OUTPUTEVENTS
        "INFUSION//AMOUNT//800002//ml": ("mL", "ml"),  # INPUTEVENTS_CV
        "INFUSION//RATE//800002//ml/hr": ("mL/h", "ml/hr"),
        "INFUSION//START//800011//mL/hour": ("mL/h", "mL/hour"),  # INPUTEVENTS_MV
        "INFUSION//END//800011//ml": ("mL", "ml"),
        "MEDICATION//START//Synthetic drug A//PO//mg": ("mg", "mg"),  # PRESCRIPTIONS
        "MEDICATION//START//Synthetic diluent//IV//mL": ("mL", "mL"),
        "SUBJECT_WEIGHT_AT_INFUSION": ("kg", "kg"),
    }
    for code, unit in expected.items():
        assert (units[code], recorded[code]) == unit, code
    assert units["LAB//RESULT//900003//UNK"] is None
    assert units["INFUSION//START//800011//UNK"] is None
    # The fixture pads some units with whitespace and leaves one blank: each code's unit is
    # stripped, a blank one is `UNK`, and no code ends in whitespace or in an empty segment.
    assert [
        code for code in units if code != code.rstrip() or code.endswith("//")
    ] == []
    # Codes without a numeric value carry no unit.
    assert units["GENDER//F"] is None
    assert units["MEDICATION//END//Synthetic drug A//PO"] is None
    # Labels still come from the item dictionaries next to the `_self` unit block.
    descriptions = dict(codes.select("code", "description").iter_rows())
    assert descriptions["LAB//RESULT//900001//mg/dL"] == "Synthetic lab A"
    assert descriptions["ICU_CHART//800001//bpm"] == "Synthetic CareVue chart item"


def test_unit_siblings_get_their_stem_as_parent_and_row(codes):
    """Codes that differ only in their unit share the code without the unit as parent, and that
    code gets a row: no unit, the description its siblings share (without their unit, where that
    is the only difference) and the parents they all have."""
    rows = {row["code"]: row for row in codes.iter_rows(named=True)}
    lab = "LAB//RESULT//900001"
    for code in (f"{lab}//mg/dL", f"{lab}//mmol/L"):
        assert rows[code]["parent_codes"] == ["LOINC//2160-0", lab], code
    assert rows[lab]["unit"] is None
    assert rows[lab]["description"] == "Synthetic lab A"
    assert rows[lab]["parent_codes"] == ["LOINC//2160-0"]

    drug = "MEDICATION//START//Synthetic drug A//PO"
    for code in (f"{drug}//mg", f"{drug}//mcg"):
        assert rows[code]["parent_codes"] == ["NDC//00006494300", drug], code
    assert rows[drug]["unit"] is None
    assert rows[drug]["parent_codes"] == ["NDC//00006494300"]

    # A MetaVision bolus start has no rate (`//UNK`) and joins its item's siblings
    # (`unknown_unit_prefixes`), so its start pairs with its end by stem.
    start = "INFUSION//START//800011"
    for code in (f"{start}//mL/hour", f"{start}//UNK"):
        assert rows[code]["parent_codes"] == [start], code
    assert rows["INFUSION//END//800011//ml"]["parent_codes"] == [
        "INFUSION//END//800011"
    ]
    # A unit-suffixed code without a sibling gets its stem too (`link_single_units`); a lab code
    # without a unit does not, as `UNK` there is no unit to strip.
    assert rows["LAB//RESULT//900002//mEq/L"]["parent_codes"] == [
        "LOINC//2951-2",
        "LAB//RESULT//900002",
    ]
    assert not rows["LAB//RESULT//900003//UNK"]["parent_codes"]
    assert "LAB//RESULT//900003" not in rows


def test_constant_codes_are_plain_literals(raw_cfg: dict):
    """The five constant codes are plain literals, not read from constant `_table.cols` columns:
    MEDS-Extract >= 0.8.1 attaches `_self` metadata to literal codes (mmcdermott/MEDS_extract#166)."""
    literals = {}
    for table, name, event in _events(raw_cfg):
        code = str(event["code"]).strip()
        assert not code.startswith("$"), (
            f"{table}/{name}: code read from a column: {code}"
        )
        if m := re.fullmatch(r"[A-Z_]+", code):
            literals[m.group(0)] = event["_metadata"]["_self"]["description"]
    assert set(literals) == {
        "ED_REGISTRATION",
        "ED_OUT",
        "MEDS_BIRTH",
        "MEDS_DEATH",
        "SUBJECT_WEIGHT_AT_INFUSION",
    }
    assert all(literals.values())
    for table, body in raw_cfg.items():
        cols = body.get("_table", {}).get("cols", {}) if isinstance(body, dict) else {}
        assert not any(c.startswith("_code") for c in cols), (
            f"{table}: constant code column"
        )
