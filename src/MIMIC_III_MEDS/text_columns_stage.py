"""The ``mimic3_text_columns`` pre-stage: re-read raw tables with chosen columns kept as text.

MEDS-Extract types each CSV column from its values (polars' full-file inference), and it has no
way yet to declare a column's type (mmcdermott/MEDS_extract#143). MIMIC-III's ICD-9 procedure codes
are digits only, so ``PROCEDURES_ICD.icd9_code`` and ``D_ICD_PROCEDURES.icd9_code`` are read as
integers and lose their leading zeros. Unlike an NDC (always 11 digits) or a CPT code (always 5),
an ICD-9 procedure code has 3 or 4 digits, so the zeros cannot be padded back: ``0331`` and ``331``
are different procedures, and in the dictionary 73 of the 3,882 codes would collide.

This stage runs before ``convert_to_parquet`` (the spec's ``etl.pre_stages``). For each table it
is given, it reads the raw CSV with every column as text, types every column *not* named the way
MEDS-Extract would (:func:`MEDS_extract.io.infer_column_dtypes`), and writes
``<stage output dir>/<TABLE>.parquet``. MEDS-Extract reads a pre-stage's output dir before the raw
input, and a parquet source keeps its types, so the named columns stay text through the ETL and
every other column has the type it would have had. Options (the spec)::

    etl:
      pre_stages:
        - mimic3_text_columns:
            columns:
              PROCEDURES_ICD: [icd9_code]
              D_ICD_PROCEDURES: [icd9_code]

A table given here must exist in the raw input (a missing one fails the stage, as it would fail
``convert_to_parquet``); a named column it does not have is an error. The stage is registered in
the ``MEDS_transforms.stages`` entry-point group (pyproject.toml).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import polars as pl

STAGE_NAME = "mimic3_text_columns"


def read_with_text_columns(fp: Path, text_columns: Sequence[str]) -> pl.DataFrame:
    """Read one raw table, with ``text_columns`` as text and every other column typed as
    MEDS-Extract types a CSV column.

    Examples:
        >>> import tempfile
        >>> with tempfile.TemporaryDirectory() as d:
        ...     fp = Path(d) / "D_ICD_PROCEDURES.csv"
        ...     _ = fp.write_text("row_id,icd9_code,short_title\\n1,0331,Vasc access\\n2,331,Lung bx\\n")
        ...     df = read_with_text_columns(fp, ["icd9_code"])
        >>> dict(df.schema) == {"row_id": pl.Int64, "icd9_code": pl.String, "short_title": pl.String}
        True
        >>> df["icd9_code"].to_list()
        ['0331', '331']

        A parquet source keeps its types; the named columns are cast to text (leading zeros a
        writer already dropped cannot come back):

        >>> with tempfile.TemporaryDirectory() as d:
        ...     fp = Path(d) / "PROCEDURES_ICD.parquet"
        ...     pl.DataFrame({"icd9_code": ["0331"], "seq_num": [1]}).write_parquet(fp)
        ...     dict(read_with_text_columns(fp, ["icd9_code"]).schema)
        {'icd9_code': String, 'seq_num': Int64}

        A named column the table does not have is an error:

        >>> with tempfile.TemporaryDirectory() as d:
        ...     fp = Path(d) / "PROCEDURES_ICD.csv"
        ...     _ = fp.write_text("row_id,icd_code\\n1,0331\\n")
        ...     read_with_text_columns(fp, ["icd9_code"])
        Traceback (most recent call last):
            ...
        ValueError: PROCEDURES_ICD.csv has no column(s) ['icd9_code'] (columns: ['row_id', 'icd_code'])
    """
    from MEDS_extract.io import infer_column_dtypes

    suffixes = "".join(fp.suffixes).lower()
    if suffixes.endswith((".parquet", ".par")):
        df = pl.read_parquet(fp)
    else:
        # polars decompresses a gzipped CSV itself.
        df = pl.read_csv(fp, infer_schema=False)
    missing = [c for c in text_columns if c not in df.columns]
    if missing:
        raise ValueError(
            f"{fp.name} has no column(s) {missing} (columns: {df.columns})"
        )
    if suffixes.endswith((".parquet", ".par")):
        return df.with_columns(pl.col(c).cast(pl.String) for c in text_columns)
    others = [c for c in df.columns if c not in text_columns]
    dtypes = infer_column_dtypes(df.select(others).lazy())
    return df.with_columns(pl.col(c).cast(dtypes[c]) for c in others)


def stage_text_columns(
    input_dir: Path, output_dir: Path, columns: Mapping[str, Sequence[str]]
) -> list[Path]:
    """Write ``<output_dir>/<TABLE>.parquet`` for each table in ``columns``; return the paths."""
    from MEDS_extract.io import resolve_source_files

    output_dir.mkdir(parents=True, exist_ok=True)
    written = []
    for table, text_columns in columns.items():
        fps = resolve_source_files(input_dir, table)
        if len(fps) != 1:
            raise ValueError(
                f"{table}: expected one raw file under {input_dir}, found {[str(fp) for fp in fps]}"
            )
        df = read_with_text_columns(Path(fps[0]), list(text_columns))
        out_fp = output_dir / f"{table}.parquet"
        tmp_fp = output_dir / f".{table}.parquet.tmp"
        df.write_parquet(tmp_fp)
        tmp_fp.replace(out_fp)
        written.append(out_fp)
    return written


def _main(cfg: Any) -> None:
    """Stage the configured tables (worker 0 only; the tables are small)."""
    if cfg.worker != 0:
        return
    columns = {
        str(table): [str(c) for c in cols]
        for table, cols in (cfg.stage_cfg.columns or {}).items()
    }
    stage_text_columns(Path(cfg.input_dir), Path(cfg.stage_cfg.output_dir), columns)


try:
    from MEDS_transforms.stages import Stage
except ModuleNotFoundError as error:  # pragma: no cover - depends on the environment
    if error.name != "MEDS_transforms":
        raise
    main = _main
else:
    main = Stage.register(
        main_fn=_main,
        stage_name=STAGE_NAME,
        is_metadata=False,
        default_config={"columns": {}},
    )
