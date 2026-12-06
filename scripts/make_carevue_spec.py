#!/usr/bin/env python3
"""Write src/MIMIC_III_MEDS/messy_carevue.yaml, the MIMIC-III-CareVue spec, from messy.yaml.

The CareVue subset is a dataset of its own (`meds-extract-run spec=MIMIC-III-CareVue`), but its
tables are MIMIC-III's, so its spec is the MIMIC-III spec with three text edits:

- the header comment says the file is generated, and from what;
- the `dataset` source bucket points at the CareVue subset's PhysioNet project (`mimic3-carevue`)
  instead of full MIMIC-III (`mimiciii`); the `demo` bucket, the open MIMIC-III demo, is kept, so
  that `spec=MIMIC-III-CareVue dataset_key=demo` builds the demo under the CareVue name;
- `etl.dataset_name` is `MIMIC-III-CareVue`.

Everything else, comments included, is copied unchanged. MEDS-Extract has no way for one spec to
extend another, hence the copy. Rerun this script after every change to messy.yaml;
tests/test_messy_config.py fails while the committed file differs from what it writes.

Usage:
    scripts/make_carevue_spec.py          # (re)write messy_carevue.yaml
    scripts/make_carevue_spec.py --check  # exit 1 if messy_carevue.yaml is out of date
"""

import argparse
import re
import sys
from pathlib import Path

PKG_DIR = Path(__file__).resolve().parent.parent / "src" / "MIMIC_III_MEDS"
SOURCE = PKG_DIR / "messy.yaml"
TARGET = PKG_DIR / "messy_carevue.yaml"

HEADER = """\
# GENERATED FILE, DO NOT EDIT. scripts/make_carevue_spec.py writes it from messy.yaml, the MIMIC-III
# spec, changing only this header, the `dataset` source bucket and `etl.dataset_name`. Edit messy.yaml
# and rerun the script; tests/test_messy_config.py fails while this file is out of date.
#
# The MIMIC-III Clinical Database CareVue subset v1.4 as a MEDS dataset of its own, registered with
# `meds-extract-run` under the name `MIMIC-III-CareVue` (see pyproject.toml). Every build of this spec
# is named MIMIC-III-CareVue, the demo build (the open MIMIC-III demo, for quick checks) included:
#
#     meds-extract-run spec=MIMIC-III-CareVue output_dir=$OUT                   # CareVue subset v1.4
#     meds-extract-run spec=MIMIC-III-CareVue dataset_key=demo output_dir=$OUT  # open 100-patient demo
#
# The CareVue subset has MIMIC-III's layout, with every table present, so the event blocks below are
# the same as in messy.yaml. See the README.
"""

DATASET_BUCKET_COMMENT = """\
  # The CareVue subset v1.4 (credentialed): MIMIC-III patients with a CareVue ICU stay who are not in
  # MIMIC-IV (admissions 2001-2008). Its INPUTEVENTS_MV and PROCEDUREEVENTS_MV are empty (no
  # MetaVision stays) but are still downloaded: the spec reads them, and an empty table gives no events.
"""

DATASET_NAME = """\
  # The name `metadata/dataset.json` records, for the CareVue subset and for the demo build alike.
  dataset_name: MIMIC-III-CareVue
"""


def _replace_once(pattern: str, repl: str, text: str, what: str) -> str:
    """Replace the one match of `pattern` (multiline regex) with `repl`, or fail naming `what`."""
    new, n = re.subn(pattern, lambda _: repl, text, flags=re.MULTILINE)
    if n != 1:
        raise SystemExit(
            f"{SOURCE.name}: expected exactly one {what}, found {n}; update {Path(__file__).name}."
        )
    return new


def carevue_spec(messy: str) -> str:
    """The text of messy_carevue.yaml for the text of messy.yaml."""
    # The leading comment block, up to the `sources:` line.
    text = _replace_once(
        r"\A(?:#.*\n|\n)*(?=^sources:$)", HEADER + "\n", messy, "header comment"
    )
    # The comment lines right above the `dataset:` bucket (back to a bare `#` line or the previous
    # key), and the bucket's own lines, whose base URL is switched to the CareVue project.
    bucket = re.search(
        r"(?:^  # .*\n)*^  dataset:\n(?:^    .*\n)+", text, flags=re.MULTILINE
    )
    if bucket is None:
        raise SystemExit(
            f"{SOURCE.name}: no `dataset:` source bucket; update {Path(__file__).name}."
        )
    body = bucket.group(0)[bucket.group(0).index("  dataset:\n") :]
    old_url, new_url = (
        "https://physionet.org/files/mimiciii/",
        "https://physionet.org/files/mimic3-carevue/",
    )
    if body.count(old_url) != 1:
        raise SystemExit(
            f"{SOURCE.name}: the `dataset` bucket should name {old_url} once."
        )
    text = (
        text[: bucket.start()]
        + DATASET_BUCKET_COMMENT
        + body.replace(old_url, new_url)
        + text[bucket.end() :]
    )
    # `etl.dataset_name` and the comment lines right above it.
    return _replace_once(
        r"(?:^  # .*\n)*^  dataset_name: MIMIC-III\n",
        DATASET_NAME,
        text,
        "etl.dataset_name",
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--check", action="store_true", help="only check that the file is up to date"
    )
    args = parser.parse_args()
    expected = carevue_spec(SOURCE.read_text())
    if args.check:
        if not TARGET.is_file() or TARGET.read_text() != expected:
            print(
                f"{TARGET.relative_to(PKG_DIR.parent.parent)} is out of date with {SOURCE.name}; "
                f"run scripts/{Path(__file__).name}.",
                file=sys.stderr,
            )
            return 1
        return 0
    TARGET.write_text(expected)
    print(f"Wrote {TARGET.relative_to(PKG_DIR.parent.parent)}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
