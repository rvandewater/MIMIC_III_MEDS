"""MIMIC-III codes that end in a unit, tested with suMEDS's shared `UnitComponentContract`.

The contract finds every code of the spec whose last component is a unit and evaluates it with
dftly, as MEDS-Extract does: the component is the unit stripped, `UNK` where a row records none
or a blank one, and the `unit` metadata stays the raw column. `expected_unit_events` pins the
events it finds, so a new code that ends in a unit is a conscious change here.
"""

from sumeds.testing.contracts import UnitComponentContract


class TestUnitComponents(UnitComponentContract):
    spec = "MIMIC-III"
    expected_unit_events = (
        "LABEVENTS/lab",
        "PRESCRIPTIONS/prescription_start",
        "CHARTEVENTS/event",
        "OUTPUTEVENTS/output",
        "INPUTEVENTS_CV/input_amount",
        "INPUTEVENTS_CV/input_rate",
        "INPUTEVENTS_MV/input_start",
        "INPUTEVENTS_MV/input_end",
    )
    require_unit_in_code = True
    # CHARTEVENTS and OUTPUTEVENTS drop rows flagged as errors (`error` / `iserror` = 1), which the
    # contract's default dummy value `1` would be.
    dummy_values = {"error": "0", "iserror": "0"}
