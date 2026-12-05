"""The packaged suMEDS rules load in suMEDS and match the codes this ETL writes.

suMEDS validates the rules file itself (``sumeds.load_rules``) and resolves codes with the rule
objects its enrichment uses, so these tests only state what MIMIC-III's codes must resolve to. The
example codes are rendered from the ETL's own ``messy.yaml`` templates with synthetic values, and
``test_rules_match_the_codes_the_etl_writes`` checks the codes of the ETL run over the synthetic
release of ``conftest.py``.
"""

from importlib.resources import files
from pathlib import Path

import polars as pl
import pytest
import yaml
from dftly import Parser
from sumeds import OntologyRules, load_rules, registered_rules

from MIMIC_III_CareVue_MEDS import MESSY_CFG, PIPELINE_NAME, __package_name__

RULES_FP = (
    Path(__file__).parents[1] / "src" / "MIMIC_III_CareVue_MEDS" / "sumeds_rules.yaml"
)


@pytest.fixture(scope="module")
def rules() -> OntologyRules:
    return load_rules(RULES_FP)


@pytest.fixture(scope="module")
def raw_cfg() -> dict:
    return yaml.safe_load(Path(str(MESSY_CFG)).read_text())


def _rule(rules: OntologyRules, rule_id: str):
    for rule in (*rules.vocabulary_rules, *rules.hierarchy):
        if rule.id == rule_id:
            return rule
    raise KeyError(rule_id)


def _render(template: str, **values: str) -> str:
    """Evaluate a ``messy.yaml`` code template with dftly, as MEDS-Extract does, on one row of
    synthetic column values; a column not given is null."""
    node = Parser()(template)
    columns = sorted(node.referenced_columns)
    row = pl.DataFrame(
        {c: [values.get(c)] for c in columns}, schema={c: pl.String for c in columns}
    )
    return row.select(node.polars_expr).item()


def test_rules_file_is_packaged():
    assert files(__package_name__).joinpath("sumeds_rules.yaml").is_file()


def test_rules_are_registered_under_the_spec_name():
    """The spec's `sumeds_enrich` stage and `--rules MIMIC-III` find the rules by this entry point."""
    assert registered_rules()[PIPELINE_NAME] == f"{__package_name__}:sumeds_rules.yaml"
    assert load_rules(PIPELINE_NAME) == load_rules(RULES_FP)


def test_icd_parents_come_from_the_icd_rules(rules: OntologyRules):
    rule = _rule(rules, "mimic3-icd-parents-in-dataset")
    assert rule.mode == "ontology"
    assert set(rule.rules) == {"mimic3-icd9cm-diagnoses", "mimic3-icd9-procedures"}


@pytest.mark.parametrize(
    "icd9_code,expected",
    [
        ("4019", "401.9"),
        ("0389", "038.9"),
        ("V1052", "V10.52"),
        ("E8889", "E888.9"),
        ("428", "428"),
    ],
)
def test_icd9_diagnosis_rule_restores_the_dot(raw_cfg, rules, icd9_code, expected):
    code = _render(raw_cfg["DIAGNOSES_ICD"]["diagnosis"]["code"], icd9_code=icd9_code)
    assert code == f"DIAGNOSIS//ICD//9CM//{icd9_code}"
    resolved = {rule.id: rule.resolve(code) for rule in rules.ontology}
    assert {k: v for k, v in resolved.items() if v is not None} == {
        "mimic3-icd9cm-diagnoses": expected
    }


@pytest.mark.parametrize(
    "icd9_code,expected",
    [("0331", "03.31"), ("331", "33.1"), ("9604", "96.04"), ("01", "01")],
)
def test_icd9_procedure_rule_restores_the_dot(raw_cfg, rules, icd9_code, expected):
    code = _render(raw_cfg["PROCEDURES_ICD"]["procedure"]["code"], icd9_code=icd9_code)
    assert code == f"PROCEDURE//ICD//9CM//{icd9_code}"
    resolved = {rule.id: rule.resolve(code) for rule in rules.ontology}
    assert {k: v for k, v in resolved.items() if v is not None} == {
        "mimic3-icd9-procedures": expected
    }


def test_icd_rules_skip_unknown_codes(raw_cfg, rules):
    for code in (
        _render(
            raw_cfg["DIAGNOSES_ICD"]["diagnosis"]["code"]
        ),  # DIAGNOSIS//ICD//9CM//UNK
        _render(raw_cfg["PROCEDURES_ICD"]["procedure"]["code"]),
    ):
        for rule in rules.ontology:
            assert rule.resolve(code) is None, (rule.id, code)


def test_gender_rule(raw_cfg, rules):
    template = raw_cfg["PATIENTS"]["gender"]["code"]
    rule = _rule(rules, "mimic3-gender")
    assert rule.resolve(_render(template, gender="F")) == "F"
    assert rule.resolve(_render(template, gender="M")) == "M"
    assert rule.resolve(_render(template)) is None  # GENDER//UNK


def test_rules_match_the_codes_the_etl_writes(
    rules: OntologyRules, codes: pl.DataFrame
):
    """Over a real ETL run, each code family meets exactly the rule written for it, and no other
    code matches any rule."""
    matched = {}
    for code in codes["code"]:
        hits = [rule.id for rule in rules.ontology if rule.resolve(code) is not None]
        hits += [rule.id for rule in rules.crosswalk if rule.key(code) is not None]
        assert len(hits) <= 1, f"{code} matches several rules: {hits}"
        if hits:
            matched[code] = hits[0]
    assert matched == {
        "DIAGNOSIS//ICD//9CM//2500": "mimic3-icd9cm-diagnoses",
        "DIAGNOSIS//ICD//9CM//4019": "mimic3-icd9cm-diagnoses",
        "DIAGNOSIS//ICD//9CM//428": "mimic3-icd9cm-diagnoses",
        "DIAGNOSIS//ICD//9CM//4280": "mimic3-icd9cm-diagnoses",
        "DIAGNOSIS//ICD//9CM//E8889": "mimic3-icd9cm-diagnoses",
        "DIAGNOSIS//ICD//9CM//V1052": "mimic3-icd9cm-diagnoses",
        "PROCEDURE//ICD//9CM//0331": "mimic3-icd9-procedures",
        "PROCEDURE//ICD//9CM//331": "mimic3-icd9-procedures",
        "PROCEDURE//ICD//9CM//3601": "mimic3-icd9-procedures",
        "PROCEDURE//ICD//9CM//9604": "mimic3-icd9-procedures",
        "GENDER//F": "mimic3-gender",
        "GENDER//M": "mimic3-gender",
    }
