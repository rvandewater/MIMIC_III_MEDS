"""A tiny, fully synthetic MIMIC-III-shaped release and one plain ETL run over it, shared by the tests.

The full release and the CareVue subset are credentialed, so the tests cannot download them (the
open demo is used by the demo build in CI instead). This writes a handful of made-up rows with the
MIMIC-III v1.4 layout -- upper-case file names, lower-case columns, the columns ``messy.yaml``
reads -- and runs ``meds-extract-run spec=MIMIC-III`` on them with ``do_download=false``. No values
here come from the real dataset; the item ids, titles and labels are invented.

The rows cover every event of the config and the cases it handles specially:

- ICD-9 diagnoses (one an E code, one the parent of another: ``4280`` and ``428``, one missing from
  ``D_ICD_DIAGNOSES``: ``2500``) and ICD-9 procedures (one missing from ``D_ICD_PROCEDURES``: ``3601``);
  ICD-9
  procedures with a leading zero (``0331``) next to the code it would collide with as an integer
  (``331``), in tables where every procedure code is digits only, as in MIMIC-III;
- ``LAB//RESULT//{itemid}//{unit}`` codes with LOINC codes in ``D_LABITEMS`` (one without);
- ``ICU_CHART`` rows marked as charted in error (``error`` = 1), and ``OUTPUTEVENTS`` rows with
  ``iserror`` = 1, which are dropped;
- CareVue inputs (amount and rate at one time) and MetaVision inputs and procedures (intervals);
- prescriptions whose NDCs are digits only (read as integers, leading zeros dropped), and ``0``;
- a patient older than 89, whose date of birth is 300 years before their admission;
- deaths from ``ADMISSIONS.deathtime`` and from ``PATIENTS.dod``.

``carevue_raw_dir`` is the same release shaped like the CareVue subset: the MetaVision tables are
present but hold only their header.
"""

import os
import subprocess
from pathlib import Path

import polars as pl
import pytest

# Patients 1-4. MEDS-Extract needs >= 1 per train/tuning/held_out split. Patient 2 dies in hospital
# (ADMISSIONS.deathtime, with a later dod too); patient 3 has a dod but no deathtime; patient 4 was
# over 89 at admission (dob 300 years earlier).
PATIENTS = """\
row_id,subject_id,gender,dob,dod,dod_hosp,dod_ssn,expire_flag
1,1,F,2090-05-01 00:00:00,,,,0
2,2,M,2110-01-15 00:00:00,2160-03-05 00:00:00,2160-03-02 00:00:00,2160-03-05 00:00:00,1
3,3,F,2100-07-20 00:00:00,2171-05-01 00:00:00,,2171-05-01 00:00:00,1
4,4,M,1880-09-10 00:00:00,,,,0
"""

ADMISSIONS = """\
row_id,subject_id,hadm_id,admittime,dischtime,deathtime,admission_type,admission_location,\
discharge_location,insurance,language,religion,marital_status,ethnicity,edregtime,edouttime,\
diagnosis,hospital_expire_flag,has_chartevents_data
1,1,101,2150-01-01 10:00:00,2150-01-05 12:00:00,,EMERGENCY,EMERGENCY ROOM ADMIT,HOME,Medicare,\
ENGL,CATHOLIC,MARRIED,WHITE,2150-01-01 08:00:00,2150-01-01 10:30:00,SYNTHETIC CHEST PAIN,0,1
2,2,201,2160-03-01 09:00:00,2160-03-02 18:00:00,2160-03-02 18:00:00,URGENT,TRANSFER FROM HOSP/EXTRAM,\
DEAD/EXPIRED,Medicaid,ENGL,NOT SPECIFIED,SINGLE,BLACK/AFRICAN AMERICAN,,,SYNTHETIC SEPSIS,1,1
3,3,301,2170-06-01 14:00:00,2170-06-03 11:00:00,,ELECTIVE,PHYS REFERRAL/NORMAL DELI,HOME HEALTH CARE,\
Private,,,WIDOWED,,2170-06-01 12:00:00,2170-06-01 14:30:00,,0,1
4,4,401,2180-09-10 07:00:00,2180-09-12 15:00:00,,EMERGENCY,EMERGENCY ROOM ADMIT,SNF,Medicare,ENGL,\
JEWISH,SINGLE,WHITE,2180-09-10 05:00:00,2180-09-10 07:15:00,SYNTHETIC FALL,0,1
"""

DIAGNOSES_ICD = """\
row_id,subject_id,hadm_id,seq_num,icd9_code
1,1,101,1,4280
2,1,101,2,V1052
3,2,201,1,428
4,2,201,2,E8889
5,3,301,1,4019
6,4,401,1,4280
7,4,401,2,2500
"""

D_ICD_DIAGNOSES = """\
row_id,icd9_code,short_title,long_title
1,4280,Synth 4280,Synthetic diagnosis title 4280
2,V1052,Synth V1052,Synthetic diagnosis title V1052
3,428,Synth 428,Synthetic diagnosis title 428
4,E8889,Synth E8889,Synthetic diagnosis title E8889
5,4019,Synth 4019,Synthetic diagnosis title 4019
"""

# Digits only, as in MIMIC-III: read as integers, `0331` and `331` would both be `331`.
PROCEDURES_ICD = """\
row_id,subject_id,hadm_id,seq_num,icd9_code
1,1,101,1,0331
2,2,201,1,331
3,4,401,1,9604
4,4,401,2,3601
"""

D_ICD_PROCEDURES = """\
row_id,icd9_code,short_title,long_title
1,0331,Synth 0331,Synthetic procedure title 0331
2,331,Synth 331,Synthetic procedure title 331
3,9604,Synth 9604,Synthetic procedure title 9604
"""

# drg_code digits only (read as an integer): DRG 3 must read `003`.
DRGCODES = """\
row_id,subject_id,hadm_id,drg_type,drg_code,description,drg_severity,drg_mortality
1,1,101,MS,291,SYNTHETIC HEART FAILURE,,
2,2,201,HCFA,3,SYNTHETIC DRG THREE,,
3,3,301,APR ,194,SYNTHETIC APR TITLE,2,1
"""

# cpt_cd digits only (read as an integer): `00100` must read `00100`.
CPTEVENTS = """\
row_id,subject_id,hadm_id,costcenter,chartdate,cpt_cd,cpt_number,cpt_suffix,ticket_id_seq,\
sectionheader,subsectionheader,description
1,1,101,ICU,,99291,99291,,1,Evaluation and management,Critical care services,
2,4,401,Resp,,00100,100,,1,Anesthesia,Head,
"""

# 900001 and 900002 have LOINC codes in D_LABITEMS, 900003 has none. Some units are padded with
# whitespace or blank: a code's unit is stripped, and a blank one is `UNK`, as a missing one.
LABEVENTS = """\
row_id,subject_id,hadm_id,itemid,charttime,value,valuenum,valueuom,flag
1,1,101,900001,2150-01-02 06:00:00,1.1,1.1,mg/dL,
2,1,101,900002,2150-01-02 06:00:00,140,140,mEq/L,
3,2,201,900001,2160-03-01 10:00:00,2.4,2.4," mg/dL ",abnormal
4,3,301,900003,2170-06-02 06:00:00,NEG,,"  ",
5,4,401,900001,2180-09-11 06:00:00,0.9,0.9,mg/dL,
6,4,401,900001,2180-09-11 07:00:00,0.05,0.05,mmol/L,
7,1,,900002,2149-12-20 09:00:00,138,138,mEq/L,
"""

D_LABITEMS = """\
row_id,itemid,label,fluid,category,loinc_code
1,900001,Synthetic lab A,Blood,Chemistry,2160-0
2,900002,Synthetic lab B,Blood,Chemistry,2951-2
3,900003,Synthetic lab C,Urine,Hematology,
"""

# Digits-only NDCs, as in MIMIC-III (read as integers): 00006494300 loses its zeros; 0 is none.
PRESCRIPTIONS = """\
row_id,subject_id,hadm_id,icustay_id,startdate,enddate,drug_type,drug,drug_name_poe,\
drug_name_generic,formulary_drug_cd,gsn,ndc,prod_strength,dose_val_rx,dose_unit_rx,form_val_disp,\
form_unit_disp,route
1,1,101,1001,2150-01-02 00:00:00,2150-01-04 00:00:00,MAIN,Synthetic drug A,,,SYNA,1,00006494300,\
10mg,10,mg,1,TAB,PO
2,3,301,,2170-06-01 00:00:00,2170-06-02 00:00:00,BASE,Synthetic diluent,,,SYND,,0,1L,1000," mL",\
1,BAG,IV
3,4,401,4001,2180-09-11 00:00:00,2180-09-12 00:00:00,MAIN,Synthetic drug A,,,SYNA,1,00006494300,\
500mcg,1-2,mcg,1,TAB,PO
"""

SERVICES = """\
row_id,subject_id,hadm_id,transfertime,prev_service,curr_service
1,1,101,2150-01-01 10:00:00,,MED
2,2,201,2160-03-01 09:00:00,,SURG
3,4,401,2180-09-10 07:00:00,,MED
"""

TRANSFERS = """\
row_id,subject_id,hadm_id,icustay_id,dbsource,eventtype,prev_careunit,curr_careunit,prev_wardid,\
curr_wardid,intime,outtime,los
1,1,101,,carevue,admit,,,,12,2150-01-01 10:00:00,2150-01-01 11:00:00,1
2,1,101,1001,carevue,transfer,,MICU,12,52,2150-01-01 11:00:00,2150-01-03 11:00:00,48
3,1,101,,carevue,discharge,MICU,,52,,2150-01-05 12:00:00,,
4,2,201,2001,metavision,admit,,SICU,,33,2160-03-01 09:30:00,2160-03-02 18:00:00,32.5
"""

ICUSTAYS = """\
row_id,subject_id,hadm_id,icustay_id,dbsource,first_careunit,last_careunit,first_wardid,last_wardid,\
intime,outtime,los
1,1,101,1001,carevue,MICU,MICU,52,52,2150-01-01 11:00:00,2150-01-03 11:00:00,2
2,2,201,2001,metavision,SICU,MICU,33,52,2160-03-01 09:30:00,2160-03-02 18:00:00,1.4
3,4,401,4001,carevue,CCU,CSRU,7,14,2180-09-10 08:00:00,2180-09-11 20:00:00,1.5
"""

# 800001 is a CareVue chart item, 800010 a MetaVision one. The row with error = 1 is dropped.
CHARTEVENTS = """\
row_id,subject_id,hadm_id,icustay_id,itemid,charttime,storetime,cgid,value,valuenum,valueuom,\
warning,error,resultstatus,stopped
1,1,101,1001,800001,2150-01-01 12:00:00,,,88,88,bpm,,,,NotStopd
2,4,401,4001,800001,2180-09-10 09:00:00,,,72,72,"bpm ",,,,D/C'd
3,2,201,2001,800010,2160-03-01 10:00:00,,,120,120,bpm,0,0,,
4,2,201,2001,800010,2160-03-01 11:00:00,,,999,999,bpm,1,1,,
"""

D_ITEMS = """\
row_id,itemid,label,abbreviation,dbsource,linksto,category,unitname,param_type,conceptid
1,800001,Synthetic CareVue chart item,,carevue,chartevents,,,,
2,800002,Synthetic CareVue input,,carevue,inputevents_cv,,,,
3,800003,Synthetic CareVue output,,carevue,outputevents,,,,
4,800010,Synthetic MetaVision chart item,,metavision,chartevents,,bpm,Numeric,
5,800011,Synthetic MetaVision input,,metavision,inputevents_mv,,,,
6,800012,Synthetic MetaVision procedure,,metavision,procedureevents_mv,,,,
"""

OUTPUTEVENTS = """\
row_id,subject_id,hadm_id,icustay_id,charttime,itemid,value,valueuom,storetime,cgid,stopped,newbottle,\
iserror
1,1,101,1001,2150-01-01 13:00:00,800003,250,ml,,,,,
2,4,401,4001,2180-09-10 10:00:00,800003,400,ml,,,,,
3,4,401,4001,2180-09-10 11:00:00,800003,9999,ml,,,,,1
"""

# Row 1 has an amount and a rate, row 2 only an amount, row 3 only a rate.
INPUTEVENTS_CV = """\
row_id,subject_id,hadm_id,icustay_id,charttime,itemid,amount,amountuom,rate,rateuom,storetime,cgid,\
orderid,linkorderid,stopped,newbottle,originalamount,originalamountuom,originalroute,originalrate,\
originalrateuom,originalsite
1,1,101,1001,2150-01-01 14:00:00,800002,50,ml,25,ml/hr,,,7001,7001,,,,,,,,
2,1,101,1001,2150-01-01 16:00:00,800002,40,ml,,,,,7001,7001,,,,,,,,
3,4,401,4001,2180-09-10 12:00:00,800002,,,5,mcgkgmin,,,7002,7002,,,,,,,,
"""

INPUTEVENTS_MV = """\
row_id,subject_id,hadm_id,icustay_id,starttime,endtime,itemid,amount,amountuom,rate,rateuom,storetime,\
cgid,orderid,linkorderid,ordercategoryname,secondaryordercategoryname,ordercomponenttypedescription,\
ordercategorydescription,patientweight,totalamount,totalamountuom,isopenbag,continueinnextdept,\
cancelreason,statusdescription,comments_editedby,comments_canceledby,comments_date,originalamount,\
originalrate
1,2,201,2001,2160-03-01 10:00:00,2160-03-01 12:00:00,800011,100,ml,50,mL/hour,,,8001,8001,,,,\
Continuous Med,80.5,,,0,0,0,FinishedRunning,,,,100,50
2,2,201,2001,2160-03-01 13:00:00,2160-03-01 13:01:00,800011,10,ml,,,,,8002,8002,,,,Bolus,80.5,,,\
0,0,0,FinishedRunning,,,,10,
"""

PROCEDUREEVENTS_MV = """\
row_id,subject_id,hadm_id,icustay_id,starttime,endtime,itemid,value,valueuom,location,locationcategory,\
storetime,cgid,orderid,linkorderid,ordercategoryname,secondaryordercategoryname,\
ordercategorydescription,isopenbag,continueinnextdept,cancelreason,statusdescription,\
comments_editedby,comments_canceledby,comments_date
1,2,201,2001,2160-03-01 10:30:00,2160-03-01 11:00:00,800012,30,min,,,,,9001,9001,,,Task,0,0,0,\
FinishedRunning,,,
"""

TABLES = {
    "PATIENTS": PATIENTS,
    "ADMISSIONS": ADMISSIONS,
    "DIAGNOSES_ICD": DIAGNOSES_ICD,
    "D_ICD_DIAGNOSES": D_ICD_DIAGNOSES,
    "PROCEDURES_ICD": PROCEDURES_ICD,
    "D_ICD_PROCEDURES": D_ICD_PROCEDURES,
    "DRGCODES": DRGCODES,
    "CPTEVENTS": CPTEVENTS,
    "LABEVENTS": LABEVENTS,
    "D_LABITEMS": D_LABITEMS,
    "PRESCRIPTIONS": PRESCRIPTIONS,
    "SERVICES": SERVICES,
    "TRANSFERS": TRANSFERS,
    "ICUSTAYS": ICUSTAYS,
    "CHARTEVENTS": CHARTEVENTS,
    "D_ITEMS": D_ITEMS,
    "OUTPUTEVENTS": OUTPUTEVENTS,
    "INPUTEVENTS_CV": INPUTEVENTS_CV,
    "INPUTEVENTS_MV": INPUTEVENTS_MV,
    "PROCEDUREEVENTS_MV": PROCEDUREEVENTS_MV,
}

# The CareVue subset ships these with no rows.
METAVISION_TABLES = ("INPUTEVENTS_MV", "PROCEDUREEVENTS_MV")


def _write_release(raw_dir: Path, header_only: tuple[str, ...] = ()) -> Path:
    for table, content in TABLES.items():
        if table in header_only:
            content = content.split("\n", 1)[0] + "\n"
        (raw_dir / f"{table}.csv").write_text(content)
    return raw_dir


@pytest.fixture(scope="session")
def raw_dir(tmp_path_factory) -> Path:
    """The synthetic tables, laid out as the raw MIMIC-III release (one CSV per table)."""
    return _write_release(tmp_path_factory.mktemp("mimic3_raw"))


@pytest.fixture(scope="session")
def carevue_raw_dir(tmp_path_factory) -> Path:
    """The synthetic release shaped like the CareVue subset: header-only MetaVision tables."""
    return _write_release(
        tmp_path_factory.mktemp("mimic3_carevue_raw"), METAVISION_TABLES
    )


def run_command(
    argv: list[str], env: dict[str, str] | None = None, ok: bool = True
) -> str:
    """Run a CLI, failing the test with its full output if it does not succeed (or, with
    `ok=False`, if it does); return its stderr. `env` is added to the environment."""
    result = subprocess.run(
        argv, capture_output=True, text=True, env=os.environ | (env or {})
    )
    assert (result.returncode == 0) == ok, (
        f"{argv[0]} exited with code {result.returncode}.\n"
        f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
    )
    return result.stderr


def etl_args(output_dir: Path, raw_dir: Path, spec: str = "MIMIC-III") -> list[str]:
    """`meds-extract-run` of the registered `spec` over the synthetic release."""
    return [
        "meds-extract-run",
        f"spec={spec}",
        f"output_dir={output_dir}",
        "do_download=false",
        f"input_dir={raw_dir}",
    ]


def read_events(output_dir: Path) -> pl.DataFrame:
    return pl.concat(
        [pl.read_parquet(fp) for fp in (output_dir / "data").rglob("*.parquet")],
        how="diagonal",
    )


@pytest.fixture(scope="session")
def meds_output(tmp_path_factory, raw_dir: Path) -> Path:
    """The plain ETL over the synthetic release: the spec without its suMEDS enrichment stage."""
    output_dir = tmp_path_factory.mktemp("mimic3") / "MEDS_cohort"
    run_command([*etl_args(output_dir, raw_dir), "skip_stages=[sumeds_enrich]"])
    return output_dir


@pytest.fixture(scope="session")
def events(meds_output: Path) -> pl.DataFrame:
    return read_events(meds_output)


@pytest.fixture(scope="session")
def codes(meds_output: Path) -> pl.DataFrame:
    return pl.read_parquet(meds_output / "metadata" / "codes.parquet")
