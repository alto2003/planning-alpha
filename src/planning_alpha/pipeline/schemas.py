"""pandera schemas: a snapshot that breaks these rules stops the pipeline.

Checks are deliberately about structure and plausibility, not content: the raw snapshot keeps
the source's own values, mistakes included. Cleaning happens in later steps.
"""

from __future__ import annotations

import pandas as pd
import pandera.pandas as pa

from planning_alpha.pipeline.arcgis import is_personal_field

# All 31 planning authorities as the national database names them.
PLANNING_AUTHORITIES = frozenset(
    {
        "Carlow County Council",
        "Cavan County Council",
        "Clare County Council",
        "Cork City Council",
        "Cork County Council",
        "Donegal County Council",
        "Dublin City Council",
        "Dun Laoghaire Rathdown County Council",
        "Fingal County Council",
        "Galway City Council",
        "Galway County Council",
        "Kerry County Council",
        "Kildare County Council",
        "Kilkenny County Council",
        "Laois County Council",
        "Leitrim County Council",
        "Limerick County Council",
        "Longford County Council",
        "Louth County Council",
        "Mayo County Council",
        "Meath County Council",
        "Monaghan County Council",
        "Offaly County Council",
        "Roscommon County Council",
        "Sligo County Council",
        "South Dublin County Council",
        "Tipperary County Council",
        "Waterford City and County Council",
        "Westmeath County Council",
        "Wexford County Council",
        "Wicklow County Council",
    }
)

DUBLIN_COUNCILS = (
    "Dublin City Council",
    "Dun Laoghaire Rathdown County Council",
    "Fingal County Council",
    "South Dublin County Council",
)

# Generous ITM bounds for the island of Ireland (EPSG:2157), metres.
ITM_X = (400_000, 800_000)
ITM_Y = (480_000, 1_000_000)


def _no_personal_columns(df: pd.DataFrame) -> bool:
    return not any(is_personal_field(c) for c in df.columns)


def _is_utc_datetime(s: pd.Series) -> bool:
    # Accept any time unit (ms or ns): pandas versions differ in what they read back.
    return isinstance(s.dtype, pd.DatetimeTZDtype) and str(s.dtype.tz) == "UTC"


def _date(nullable: bool = True) -> pa.Column:
    return pa.Column(
        checks=pa.Check(_is_utc_datetime, error="must be a UTC timestamp"),
        nullable=nullable,
        required=True,
    )


PLANNING_RAW = pa.DataFrameSchema(
    columns={
        "OBJECTID": pa.Column("Int64", unique=True, nullable=False),
        "PlanningAuthority": pa.Column(
            "string", pa.Check.isin(PLANNING_AUTHORITIES), nullable=False
        ),
        "ApplicationNumber": pa.Column("string", nullable=True),
        "DevelopmentDescription": pa.Column("string", nullable=True),
        "ITMEasting": pa.Column(
            "float64", pa.Check.in_range(*ITM_X, raise_warning=True), nullable=True
        ),
        "ITMNorthing": pa.Column(
            "float64", pa.Check.in_range(*ITM_Y, raise_warning=True), nullable=True
        ),
        "Decision": pa.Column("string", nullable=True),
        "NumResidentialUnits": pa.Column(
            "Int64", pa.Check.ge(0, raise_warning=True), nullable=True
        ),  # council typos (e.g. -21) warn; best_units treats them as blank
        "FloorArea": pa.Column("float64", nullable=True),
        "AreaofSite": pa.Column("float64", nullable=True),
        "ReceivedDate": _date(),
        "DecisionDate": _date(),
        "WithdrawnDate": _date(),
        "GrantDate": _date(),
        "ExpiryDate": _date(),
        "AppealRefNumber": pa.Column("string", nullable=True),
        "AppealDecision": pa.Column("string", nullable=True),
        "AppealDecisionDate": _date(),
        "FIRequestDate": _date(),
        "FIRecDate": _date(),
        # Point geometry in ITM; the national layer leaves ITMEasting/ITMNorthing empty.
        "itm_x": pa.Column(
            "float64", pa.Check.in_range(*ITM_X, raise_warning=True), nullable=True, required=False
        ),
        "itm_y": pa.Column(
            "float64", pa.Check.in_range(*ITM_Y, raise_warning=True), nullable=True, required=False
        ),
    },
    checks=[
        pa.Check(_no_personal_columns, error="personal-data column present"),
        pa.Check(lambda df: len(df) > 0, error="snapshot is empty"),
        pa.Check(
            lambda df: (
                (
                    df["DecisionDate"].isna()
                    | df["ReceivedDate"].isna()
                    | (df["DecisionDate"] >= df["ReceivedDate"] - pd.Timedelta(1, unit="D"))
                ).mean()
                >= 0.99
            ),
            error="over 1% of decisions dated before the application was received",
        ),
    ],
    strict=False,  # extra source columns are allowed; required ones must be there
    coerce=False,
)

SHD_RAW = pa.DataFrameSchema(
    columns={
        "OBJECTID": pa.Column("Int64", unique=True, nullable=False),
        "ABPCASEID": pa.Column("string", nullable=True),
        "DEVDESC": pa.Column("string", nullable=True),
        "LODGEDON": _date(),
        "DECISION": pa.Column("string", nullable=True),
        "DECIDED_ON": _date(),
        "PLANINGATY": pa.Column("string", nullable=True),
        "itm_x": pa.Column("float64", pa.Check.in_range(*ITM_X, raise_warning=True), nullable=True),
        "itm_y": pa.Column("float64", pa.Check.in_range(*ITM_Y, raise_warning=True), nullable=True),
    },
    checks=[pa.Check(_no_personal_columns, error="personal-data column present")],
    strict=False,
)

SCHEMAS: dict[str, pa.DataFrameSchema] = {"planning": PLANNING_RAW, "shd": SHD_RAW}


def validate(source: str, df: pd.DataFrame) -> pd.DataFrame:
    """Validate a raw snapshot; raises pandera.errors.SchemaErrors listing every failure."""
    return SCHEMAS[source].validate(df, lazy=True)
