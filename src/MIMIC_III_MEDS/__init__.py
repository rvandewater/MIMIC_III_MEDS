"""MIMIC-III MEDS ETL -- a MEDS-Extract pipeline for MIMIC-III v1.4.

The pipeline is `messy.yaml`, registered under the `MEDS_extract.pipelines` entry-point group as
`MIMIC-III`, and its suMEDS enrichment rules are `sumeds_rules.yaml`, registered under the same
name in the `sumeds.rules` group. The CareVue subset is a dataset of its own with its own spec,
`messy_carevue.yaml` (generated from `messy.yaml` by `scripts/make_carevue_spec.py`), registered
as `MIMIC-III-CareVue`. The only code is the `mimic3_text_columns` pre-stage
(`text_columns_stage.py`), which keeps the ICD-9 procedure codes as text.

    meds-extract-run spec=MIMIC-III output_dir=$OUTPUT_DIR                   # full MIMIC-III
    meds-extract-run spec=MIMIC-III dataset_key=demo output_dir=$OUTPUT_DIR  # open demo
    meds-extract-run spec=MIMIC-III-CareVue output_dir=$OUTPUT_DIR           # CareVue subset

Each spec names its builds after itself, the demo build included; `skip_stages=[sumeds_enrich]`
runs the ETL without its suMEDS enrichment.
"""

from importlib.metadata import PackageNotFoundError, version
from importlib.resources import files

__package_name__ = "MIMIC_III_MEDS"
# The distribution's name on PyPI, which differs from the import name.
__distribution_name__ = "MIMIC-III-MEDS"
try:
    __version__ = version(__distribution_name__)
except PackageNotFoundError:  # pragma: no cover
    __version__ = "unknown"

# The name the MIMIC-III spec registers under `MEDS_extract.pipelines` and the suMEDS rules (used by
# both specs) under `sumeds.rules`; `meds-extract-run spec=MIMIC-III` and the specs' `sumeds_enrich`
# stage resolve it.
PIPELINE_NAME = "MIMIC-III"
# The name the CareVue subset's spec registers under `MEDS_extract.pipelines`.
CAREVUE_PIPELINE_NAME = "MIMIC-III-CareVue"

MESSY_CFG = files(__package_name__).joinpath("messy.yaml")
CAREVUE_MESSY_CFG = files(__package_name__).joinpath("messy_carevue.yaml")

# Each registered spec, its file, and its `sources:` buckets (`dataset_key=...`; `dataset` is the
# default) with the dataset name every build carries: a spec's name, for the demo build as well.
SPECS = {PIPELINE_NAME: MESSY_CFG, CAREVUE_PIPELINE_NAME: CAREVUE_MESSY_CFG}
RELEASES = {
    PIPELINE_NAME: {"dataset": "MIMIC-III", "demo": "MIMIC-III"},
    CAREVUE_PIPELINE_NAME: {
        "dataset": "MIMIC-III-CareVue",
        "demo": "MIMIC-III-CareVue",
    },
}

__all__ = [
    "CAREVUE_MESSY_CFG",
    "CAREVUE_PIPELINE_NAME",
    "MESSY_CFG",
    "PIPELINE_NAME",
    "RELEASES",
    "SPECS",
    "__distribution_name__",
    "__package_name__",
    "__version__",
]
