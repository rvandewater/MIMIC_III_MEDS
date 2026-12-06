"""Validate the bundled MESSY config against the installed MEDS-Extract.

These tests need no raw data and no credentials, so they run in CI on every push. They are the
regression net for MEDS-Extract migrations: a MESSY file that stops parsing (a bad dftly
expression, a stray old key, an `etl:` option MEDS-Extract does not accept) fails here rather than
several stages into a multi-hour extraction run.
"""

import subprocess
import sys
from pathlib import Path

import pytest
import yaml
from MEDS_extract.config import MessyConfig

from MIMIC_III_MEDS import (
    CAREVUE_MESSY_CFG,
    CAREVUE_PIPELINE_NAME,
    MESSY_CFG,
    PIPELINE_NAME,
    RELEASES,
    SPECS,
)

REPO_ROOT = Path(__file__).resolve().parent.parent

EXPECTED_TABLES = {
    "ADMISSIONS": {
        "admission",
        "discharge",
        "ed_out",
        "ed_registration",
        "insurance",
        "language",
        "marital_status",
        "race",
        "religion",
    },
    "PATIENTS": {"death", "dob", "gender"},
    "DIAGNOSES_ICD": {"diagnosis"},
    "PROCEDURES_ICD": {"procedure"},
    "DRGCODES": {"drg"},
    "CPTEVENTS": {"cpt"},
    "LABEVENTS": {"lab"},
    "PRESCRIPTIONS": {"prescription_start", "prescription_stop"},
    "SERVICES": {"service"},
    "TRANSFERS": {"transfer"},
    "ICUSTAYS": {"icu_admission", "icu_discharge"},
    "CHARTEVENTS": {"event"},
    "OUTPUTEVENTS": {"output"},
    "INPUTEVENTS_CV": {"input_amount", "input_rate"},
    "INPUTEVENTS_MV": {"input_end", "input_start", "subject_weight"},
    "PROCEDUREEVENTS_MV": {"end", "start"},
}

# The source bucket each spec downloads, by `dataset_key`.
BASE_URLS = {
    (PIPELINE_NAME, "dataset"): "https://physionet.org/files/mimiciii/1.4/",
    (PIPELINE_NAME, "demo"): "https://physionet.org/files/mimiciii-demo/1.4/",
    (
        CAREVUE_PIPELINE_NAME,
        "dataset",
    ): "https://physionet.org/files/mimic3-carevue/1.4/",
    (CAREVUE_PIPELINE_NAME, "demo"): "https://physionet.org/files/mimiciii-demo/1.4/",
}


@pytest.fixture(scope="module")
def cfg() -> MessyConfig:
    return MessyConfig.load(MESSY_CFG)


@pytest.fixture(scope="module")
def by_prefix(cfg: MessyConfig) -> dict:
    return {t.input_prefix: t for t in cfg.event_tables}


@pytest.fixture
def dummy_credentials(monkeypatch):
    """Satisfy the `${oc.env:...}` interpolations in the `sources:` block.

    `selected_sources()` resolves interpolations for the selected bucket, so inspecting the
    declared sources needs the credential vars to exist. The values are never used: nothing here
    touches the network.
    """
    monkeypatch.setenv("DATASET_DOWNLOAD_USERNAME", "not-a-real-user")
    monkeypatch.setenv("DATASET_DOWNLOAD_PASSWORD", "not-a-real-password")


def test_messy_config_parses(cfg: MessyConfig):
    """Every event table, code expression, and time cast in the config is valid dftly."""
    tables = cfg.event_tables
    assert tables, "MESSY config declares no event tables."
    for table in tables:
        assert table.events, f"Table {table.input_prefix!r} declares no events."


def test_expected_tables_and_events(by_prefix: dict):
    """The config covers the MIMIC-III v1.4 tables this ETL reads, under their upper-case file names."""
    assert {
        p: {e.name for e in t.events} for p, t in by_prefix.items()
    } == EXPECTED_TABLES


def test_subject_id_is_mimic_subject_id(cfg: MessyConfig):
    """Every table inherits the global `_defaults.subject_id`."""
    for table in cfg.event_tables:
        assert table.subject_id_node is not None, table.input_prefix
        assert table.subject_id_node.referenced_columns == {"subject_id"}


def test_value_columns_are_column_reads(by_prefix: dict):
    """`numeric_value`/`text_value` read columns, not bare-string literals.

    A bare string is a LITERAL in dftly, so every raw-column read must carry a `$` prefix. This
    fails silently (wrong data, no error) rather than loudly, so it is worth pinning.
    """
    for prefix in ("LABEVENTS", "CHARTEVENTS"):
        assert {"valuenum", "value"} <= by_prefix[prefix].events[
            0
        ].referenced_columns, prefix


@pytest.mark.parametrize(("spec", "key"), sorted(BASE_URLS))
def test_each_release_has_a_physionet_source(dummy_credentials, spec: str, key: str):
    """`dataset_key` picks the spec's release (full MIMIC-III or the CareVue subset) or the open
    demo."""
    cfg = MessyConfig.load(SPECS[spec])
    sources = cfg.selected_sources(key)
    assert len(sources) == 1
    assert getattr(sources[0], "_base_url", None) == BASE_URLS[spec, key]
    assert cfg.raw_version_for(key) == "1.4"


@pytest.mark.parametrize("spec", sorted(SPECS))
def test_releases_match_the_sources_buckets(dummy_credentials, spec: str):
    """`RELEASES` lists every bucket of each spec, each build named after its spec."""
    cfg = MessyConfig.load(SPECS[spec])
    assert set(RELEASES[spec]) == {key for s, key in BASE_URLS if s == spec}
    assert set(RELEASES[spec].values()) == {cfg.dataset_name} == {spec}
    for key in RELEASES[spec]:
        assert cfg.selected_sources(key), key


def test_etl_block(cfg: MessyConfig):
    """The reserved `etl:` block carries the dataset identity, stage options, the pre-stage that keeps
    the ICD-9 procedure codes as text, and the stages that run after the ETL."""
    assert cfg.etl.dataset_name == PIPELINE_NAME
    options = cfg.etl.stage_options
    assert options["n_subjects_per_shard"] == 1000
    # The credentialed release and the open demo differ in licence, so neither descriptor is set.
    assert "license" not in options
    assert "description_uri" not in options
    assert [(s.name, s.options) for s in cfg.etl.pre_stages] == [
        (
            "mimic3_text_columns",
            {
                "columns": {
                    "PROCEDURES_ICD": ["icd9_code"],
                    "D_ICD_PROCEDURES": ["icd9_code"],
                }
            },
        )
    ]
    assert [(s.name, s.options) for s in cfg.etl.post_stages] == [
        (
            "sumeds_link_unit_siblings",
            {
                "link_single_units": True,
                "unknown_unit_prefixes": [
                    "MEDICATION//START//",
                    "INFUSION//START//",
                    "INFUSION//END//",
                    "INFUSION//AMOUNT//",
                    "INFUSION//RATE//",
                ],
            },
        ),
        ("sumeds_normalize_units", {}),
        ("sumeds_enrich", {"rules": PIPELINE_NAME}),
    ]


@pytest.mark.parametrize("spec", sorted(SPECS))
def test_registered_pipeline_name_resolves(spec: str):
    """Each `MEDS_extract.pipelines` entry point resolves to its bundled MESSY file.

    This is what makes `meds-extract-run spec=MIMIC-III output_dir=...` and
    `meds-extract-run spec=MIMIC-III-CareVue output_dir=...` work, each named after its spec.
    """
    cfg = MessyConfig.load(spec)
    assert cfg.registered_name == spec
    assert cfg.source_fp == Path(str(SPECS[spec]))
    assert cfg.dataset_name == spec
    assert [t.input_prefix for t in cfg.event_tables]


def test_carevue_spec_is_generated_from_the_mimic3_spec():
    """messy_carevue.yaml is what scripts/make_carevue_spec.py writes from messy.yaml: rerun it after
    changing messy.yaml."""
    result = subprocess.run(
        [
            sys.executable,
            "-I",
            str(REPO_ROOT / "scripts" / "make_carevue_spec.py"),
            "--check",
        ],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr


def test_carevue_spec_differs_only_in_its_source_and_name():
    """Parsed, the two specs agree everywhere but in the `dataset` source bucket and the name."""
    mimic3 = yaml.safe_load(Path(str(MESSY_CFG)).read_text())
    carevue = yaml.safe_load(Path(str(CAREVUE_MESSY_CFG)).read_text())
    assert carevue["etl"].pop("dataset_name") == CAREVUE_PIPELINE_NAME
    assert mimic3["etl"].pop("dataset_name") == PIPELINE_NAME
    (cv_source,) = carevue["sources"].pop("dataset")
    (m3_source,) = mimic3["sources"].pop("dataset")
    assert cv_source.pop("base_url").startswith(
        "https://physionet.org/files/mimic3-carevue/"
    )
    assert m3_source.pop("base_url").startswith("https://physionet.org/files/mimiciii/")
    assert cv_source == m3_source
    assert carevue == mimic3
