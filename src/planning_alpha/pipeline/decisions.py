"""Map raw council decision text to a small set of outcome categories.

Councils type decisions differently ("GRANT PERMISSION", "Conditional", "REFUSE RETENTION
PERMISSI" cut short, interim steps such as "ADDITIONAL INFORMATION" in the same field).
Rules run in order; the first match wins. Anything unmatched is UNKNOWN and goes into the
review file produced by `pa profile`, so the map can be extended by hand.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import StrEnum

import pandas as pd


class Outcome(StrEnum):
    GRANTED = "granted"
    REFUSED = "refused"
    SPLIT = "split"  # part granted, part refused
    WITHDRAWN = "withdrawn"
    INVALID = "invalid"
    INTERIM = "interim"  # a step, not a decision: further information, extension of time...
    APPEAL_WITHDRAWN = "appeal_withdrawn"
    NONE = "none"  # blank: no decision recorded yet
    OTHER = "other"  # recognised admin note, not an outcome
    UNKNOWN = "unknown"  # not matched: review by hand


FINAL_OUTCOMES = frozenset({Outcome.GRANTED, Outcome.REFUSED, Outcome.SPLIT})


@dataclass(frozen=True)
class Rule:
    pattern: re.Pattern[str]
    outcome: Outcome
    note: str


def _r(pattern: str, outcome: Outcome, note: str) -> Rule:
    return Rule(re.compile(pattern), outcome, note)


# Order matters: more specific rules first.
RULES: tuple[Rule, ...] = (
    _r(
        r"WITHDRAWN AT (ABP|ACP|APPEAL|BOARD)",
        Outcome.APPEAL_WITHDRAWN,
        "Appeal withdrawn: the council decision stands",
    ),
    # "DECLARED INVA" covers values the source cut short.
    _r(r"INVALID|DECLARED INVA", Outcome.INVALID, "Declared invalid"),
    _r(r"WITHDRAW", Outcome.WITHDRAWN, "Withdrawn, incl. Article 33 deemed withdrawn"),
    _r(r"SPLIT", Outcome.SPLIT, "Split decision"),
    _r(
        r"(GRANT|PERMIT|APPROV|CONDITIONAL).*(REFUS|REJECT)|(REFUS|REJECT).*(GRANT|APPROV)",
        Outcome.SPLIT,
        "Both grant and refuse in one decision",
    ),
    _r(r"REFUS|REJECT|\bDECLINE", Outcome.REFUSED, "Refused"),
    _r(r"UNCONDITIONAL|CONDITIONAL|\bGRANT|APPROV|PERMISSION GIVEN", Outcome.GRANTED, "Granted"),
    _r(
        r"ADDITIONAL INFO|FURTHER INFO|REQUEST AI|\bF\.?I\.?\b|CLARIFICATION|EXTENSION OF TIME|"
        r"REVISED DRAWINGS|ARTICLE 35|DEFER",
        Outcome.INTERIM,
        "Interim step, not a decision",
    ),
    _r(r"NO FEE", Outcome.OTHER, "Admin note"),
)


def normalise(text: object) -> str:
    """Upper-case, trim and collapse whitespace; missing values become ''."""
    if text is None or (isinstance(text, float) and pd.isna(text)) or text is pd.NA:
        return ""
    return re.sub(r"\s+", " ", str(text)).strip().upper()


def classify(text: object) -> Outcome:
    clean = normalise(text)
    if not clean:
        return Outcome.NONE
    for rule in RULES:
        if rule.pattern.search(clean):
            return rule.outcome
    return Outcome.UNKNOWN


def permission_kind(text: object) -> str:
    """'retention', 'outline' or 'full' (the default)."""
    clean = normalise(text)
    if "RETENTION" in clean:
        return "retention"
    if "OUTLINE" in clean:
        return "outline"
    return "full"


def classify_series(values: pd.Series) -> pd.Series:
    """Vectorised classify: maps each distinct string once.

    Works on plain object columns and Arrow-backed string columns alike (pandas 2.x and 3.x).
    """
    obj = values.astype("object")
    mapping = {u: classify(u).value for u in pd.unique(obj.dropna())}
    none = Outcome.NONE.value
    out = [none if v is None or pd.isna(v) else mapping[v] for v in obj]
    return pd.Series(out, index=values.index, dtype="string")


def review_table(
    df: pd.DataFrame, decision_col: str = "Decision", council_col: str = "PlanningAuthority"
) -> pd.DataFrame:
    """Every distinct raw decision string per council with its mapped outcome and count."""
    grouped = (
        df.assign(_raw=df[decision_col].map(normalise))
        .groupby([council_col, "_raw"], dropna=False)
        .size()
        .reset_index(name="count")
        .rename(columns={"_raw": "decision_normalised"})
    )
    grouped["outcome"] = grouped["decision_normalised"].map(lambda s: classify(s).value)
    return grouped.sort_values([council_col, "count"], ascending=[True, False]).reset_index(
        drop=True
    )


_CASE_NUMBER = r"\d{4,}"


def appeal_flag(refs: pd.Series, appeal_outcomes: pd.Series) -> pd.Series:
    """True where a scheme really went to appeal. Councils fill the reference field with blanks,
    "n/a" or bare prefixes like "PL06D.", so a reference counts only if it holds a case number
    (4+ digits), or the appeal decision itself is a real outcome."""
    ref = refs.astype("string").str.strip()
    has_ref = ref.str.contains(_CASE_NUMBER, regex=True).fillna(False).astype(bool)
    decided = (
        appeal_outcomes.isin(
            [
                Outcome.GRANTED.value,
                Outcome.REFUSED.value,
                Outcome.SPLIT.value,
                Outcome.APPEAL_WITHDRAWN.value,
                Outcome.WITHDRAWN.value,
            ]
        )
        .fillna(False)
        .astype(bool)
    )
    return (has_ref | decided).astype(bool)
