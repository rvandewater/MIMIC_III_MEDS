"""MIMIC-III MEDS ETL -- a MEDS-Extract pipeline for MIMIC-III v1.4.

The pipeline is `messy.yaml`, registered under the `MEDS_extract.pipelines` entry-point group as
`MIMIC-III`, and its suMEDS enrichment rules are `sumeds_rules.yaml`, registered under the same
name in the `sumeds.rules` group. The only code is the `mimic3_text_columns` pre-stage
(`text_columns_stage.py`), which keeps the ICD-9 procedure codes as text. One spec builds three
releases, chosen with `dataset_key`:

    meds-extract-run spec=MIMIC-III output_dir=$OUTPUT_DIR                      # full MIMIC-III
    meds-extract-run spec=MIMIC-III dataset_key=carevue output_dir=$OUTPUT_DIR  # CareVue subset
    meds-extract-run spec=MIMIC-III dataset_key=demo output_dir=$OUTPUT_DIR     # open demo

and the ETL without its suMEDS enrichment with `skip_stages=[sumeds_enrich]` added.
"""

from importlib.metadata import PackageNotFoundError, version
from importlib.resources import files

__package_name__ = "MIMIC_III_CareVue_MEDS"
# The distribution's name on PyPI, which differs from the import name.
__distribution_name__ = "MIMIC-III-MEDS"
try:
    __version__ = version(__distribution_name__)
except PackageNotFoundError:  # pragma: no cover
    __version__ = "unknown"

# The name this ETL registers under `MEDS_extract.pipelines` and its rules under `sumeds.rules`;
# `meds-extract-run spec=MIMIC-III` and the spec's `sumeds_enrich` stage resolve it, and
# MEDS-Extract uses it as the default dataset name.
PIPELINE_NAME = "MIMIC-III"

# The `sources:` buckets of the spec (`dataset_key=...`) and the dataset name each release's MEDS
# build should carry. `dataset` is the default bucket.
RELEASES = {
    "dataset": "MIMIC-III",
    "carevue": "MIMIC-III-CareVue",
    "demo": "MIMIC-III-Demo",
}

MESSY_CFG = files(__package_name__).joinpath("messy.yaml")

__all__ = [
    "MESSY_CFG",
    "PIPELINE_NAME",
    "RELEASES",
    "__distribution_name__",
    "__package_name__",
    "__version__",
]
