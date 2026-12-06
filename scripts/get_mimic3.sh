#!/usr/bin/env bash
# Download the MIMIC-III Clinical Database CareVue subset v1.4 (or the full MIMIC-III v1.4, or the
# open demo) from PhysioNet, minus the files the MEDS ETL does not need.
#
#   https://physionet.org/content/mimic3-carevue/1.4/   (credentialed access; CITI "Data or Specimens
#   Only Research"; sign the DUA on that page first)
#   https://physionet.org/content/mimiciii/1.4/         (--full; same credentialing, its own DUA)
#
# The download goes through MEDS-Extract's own downloader (`meds-extract-download`), the same one
# `meds-extract-run` uses in the published *_MEDS ETLs. It reads the release's SHA256SUMS.txt,
# fetches only the files the globs below keep, checks every file against its SHA-256, resumes
# interrupted runs and skips files that already verify. A re-run is cheap.
#
# Usage:
#   ./get_mimic3.sh [--dest DIR] [--with-notes] [--list] [--full|--demo] [--concurrency N]
#
#   --dest DIR       where the tables go (default: $MIMIC3_CAREVUE_DIR, else ./mimic3-carevue-1.4)
#   --full           the full MIMIC-III v1.4 instead of the CareVue subset (default dir ./mimiciii-1.4)
#   --with-notes     also fetch NOTEEVENTS (free-text notes; skipped by default)
#   --list           only print which files would be fetched or skipped, then stop
#   --demo           use the open MIMIC-III demo (100 patients, no login) to test the setup
#   --concurrency N  parallel file transfers (default 4)
#
# Credentials: DATASET_DOWNLOAD_USERNAME / DATASET_DOWNLOAD_PASSWORD (the variables the *_MEDS
# specs read). If they are unset and the shell is interactive, the script asks for them, and the
# password never appears on a command line (where other users of the node could see it in `ps`).
#
# On an HPC cluster: run this on a login or data-transfer node (compute nodes often have no
# internet), inside tmux or screen so a dropped SSH session does not stop it. Re-running after an
# interruption picks up where it stopped. Needs uv (https://docs.astral.sh/uv/) or Python >= 3.11.4.
#
# What is skipped, and why:
#   NOTEEVENTS                          free text; MEDS ETLs do not read it (add --with-notes)
#   checksum_md5_*                      MD5 lists; the SHA256SUMS.txt check replaces them
# INPUTEVENTS_MV and PROCEDUREEVENTS_MV are empty in the CareVue subset ("These tables are empty as
# no patients were admitted using the MetaVision system") but are fetched: the ETL reads every table
# it declares, and an empty one gives no events.
# PhysioNet's file names may be upper or lower case, so every glob is given in both.
set -euo pipefail

DEST="${MIMIC3_CAREVUE_DIR:-$PWD/mimic3-carevue-1.4}"
WITH_NOTES=0
LIST_ONLY=0
DEMO=0
FULL=0
CONCURRENCY=4
MEDS_EXTRACT_REQ='MEDS-extract[download]>=0.9.2,<0.10'

while [[ $# -gt 0 ]]; do
  case "$1" in
    --dest) DEST="$2"; shift 2 ;;
    --with-notes) WITH_NOTES=1; shift ;;
    --list) LIST_ONLY=1; shift ;;
    --demo) DEMO=1; shift ;;
    --full) FULL=1; shift ;;
    --concurrency) CONCURRENCY="$2"; shift 2 ;;
    -h|--help) sed -n '2,40p' "$0"; exit 0 ;;
    *) echo "Unknown option: $1 (see --help)" >&2; exit 2 ;;
  esac
done

[[ $DEMO -eq 1 && $FULL -eq 1 ]] && { echo "Pass --demo or --full, not both." >&2; exit 2; }
if [[ $DEMO -eq 1 ]]; then
  KEY=demo
  [[ "$DEST" == "$PWD/mimic3-carevue-1.4" ]] && DEST="$PWD/mimiciii-demo-1.4"
else
  # The bucket names of the download spec below: `dataset` is the full release (the `dataset` bucket
  # of the ETL's MIMIC-III spec), `carevue` the CareVue subset (the `dataset` bucket of its
  # MIMIC-III-CareVue spec).
  if [[ $FULL -eq 1 ]]; then
    KEY=dataset
    [[ "$DEST" == "$PWD/mimic3-carevue-1.4" ]] && DEST="$PWD/mimiciii-1.4"
  else
    KEY=carevue
  fi
  if [[ -z "${DATASET_DOWNLOAD_USERNAME:-}" || -z "${DATASET_DOWNLOAD_PASSWORD:-}" ]]; then
    if [[ ! -t 0 ]]; then
      echo "Set DATASET_DOWNLOAD_USERNAME and DATASET_DOWNLOAD_PASSWORD (no terminal to ask on)." >&2
      exit 2
    fi
    read -r -p "PhysioNet username: " DATASET_DOWNLOAD_USERNAME
    read -r -s -p "PhysioNet password: " DATASET_DOWNLOAD_PASSWORD; echo
  fi
  export DATASET_DOWNLOAD_USERNAME DATASET_DOWNLOAD_PASSWORD
fi

mkdir -p "$DEST"
SPEC="$DEST/.download_spec.yaml"

# Both cases of each skipped table.
excludes=("checksum_md5_*")
[[ $WITH_NOTES -eq 0 ]] && excludes+=("NOTEEVENTS*" "noteevents*")
exclude_yaml=""
for g in "${excludes[@]}"; do exclude_yaml+="        - \"$g\""$'\n'; done

# A spec holding only a `sources:` block, in the shape of the ETL's specs (messy.yaml and
# messy_carevue.yaml), with the three releases side by side.
cat > "$SPEC" <<EOF
sources:
  dataset_version:
    dataset: "1.4"
    carevue: "1.4"
    demo: "1.4"
  dataset:
    - type: physionet
      base_url: https://physionet.org/files/mimiciii/\${sources.dataset_version.dataset}
      username: \${oc.env:DATASET_DOWNLOAD_USERNAME}
      password: \${oc.env:DATASET_DOWNLOAD_PASSWORD}
      exclude:
${exclude_yaml}  carevue:
    - type: physionet
      base_url: https://physionet.org/files/mimic3-carevue/\${sources.dataset_version.carevue}
      username: \${oc.env:DATASET_DOWNLOAD_USERNAME}
      password: \${oc.env:DATASET_DOWNLOAD_PASSWORD}
      exclude:
${exclude_yaml}  demo:
    - type: physionet
      base_url: https://physionet.org/files/mimiciii-demo/\${sources.dataset_version.demo}
      exclude:
${exclude_yaml}
EOF

# Run a MEDS-Extract command: uvx (isolated, cached), an installed copy, or a private venv.
run_mx() {
  local cmd="$1"; shift
  if command -v uvx >/dev/null 2>&1; then
    uvx --quiet --python ">=3.11.4,<3.14" --from "$MEDS_EXTRACT_REQ" "$cmd" "$@"
  elif command -v "$cmd" >/dev/null 2>&1; then
    "$cmd" "$@"
  else
    local venv="$DEST/.download-venv"
    if [[ ! -x "$venv/bin/$cmd" ]]; then
      python3 -m venv "$venv"
      "$venv/bin/pip" install --quiet "$MEDS_EXTRACT_REQ"
    fi
    "$venv/bin/$cmd" "$@"
  fi
}

if [[ $LIST_ONLY -eq 1 ]]; then
  LIST_PY="$DEST/.list_files.py"
  cat > "$LIST_PY" <<'PY'
import sys

from omegaconf import OmegaConf

from MEDS_extract.download.spec import source_from_config

spec_path, key = sys.argv[1], sys.argv[2]
spec = OmegaConf.load(spec_path)
# Resolve only the selected bucket: the other one may reference unset credential variables.
for cfg in OmegaConf.to_container(spec.sources[key], resolve=True):
    unfiltered = {k: v for k, v in cfg.items() if k not in ("include", "exclude")}
    with source_from_config(cfg) as kept_src, source_from_config(unfiltered) as all_src:
        kept = {f.rel_path for f in kept_src.files}
        for rel_path in sorted(f.rel_path for f in all_src.files):
            print(("  fetch  " if rel_path in kept else "  skip   ") + rel_path)
        print(f"{len(kept)} of {all_src.n_files} files would be fetched.")
PY
  if command -v uvx >/dev/null 2>&1; then
    uvx --quiet --python ">=3.11.4,<3.14" --from "$MEDS_EXTRACT_REQ" python -I "$LIST_PY" "$SPEC" "$KEY"
  elif command -v meds-extract-download >/dev/null 2>&1; then
    # The Python next to the installed command has MEDS-Extract.
    "$(dirname "$(command -v meds-extract-download)")/python" -I "$LIST_PY" "$SPEC" "$KEY"
  else
    run_mx meds-extract-download --help >/dev/null  # creates the private venv
    "$DEST/.download-venv/bin/python" -I "$LIST_PY" "$SPEC" "$KEY"
  fi
  exit 0
fi

echo "Downloading ($KEY) into $DEST"
run_mx meds-extract-download "spec=$SPEC" "output_dir=$DEST" "key=$KEY" "concurrency=$CONCURRENCY"
echo "Done. Files in $DEST:"
find "$DEST" -maxdepth 1 -type f ! -name '.*' -exec ls -lh {} +
