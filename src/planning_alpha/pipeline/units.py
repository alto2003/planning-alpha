"""Read the number of new homes from a planning description.

Some councils (e.g. Dún Laoghaire-Rathdown) leave NumResidentialUnits blank, so the count
has to come from text such as "construction of 24 no. houses and 36 no. apartments".

Approach (simple on purpose, so it can be explained and tested):
1. Find "<number> [no.] <home word>" mentions; numbers may be digits or words.
2. Ignore mentions in a demolition clause and non-residential "units" (retail, office...).
3. Total = the larger of (a stated total of homes/units) and (the sum of house/apartment parts).
Student bed spaces are counted separately and never added to homes.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

import pandas as pd

_WORDS = {
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
    "thirteen": 13,
    "fourteen": 14,
    "fifteen": 15,
    "sixteen": 16,
    "seventeen": 17,
    "eighteen": 18,
    "nineteen": 19,
    "twenty": 20,
    "thirty": 30,
    "forty": 40,
    "fifty": 50,
    "sixty": 60,
    "seventy": 70,
    "eighty": 80,
    "ninety": 90,
}
_NUM = (
    r"(?P<num>\d{1,4}|(?:twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety)"
    r"(?:[- ](?:one|two|three|four|five|six|seven|eight|nine))?|"
    r"one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|"
    r"fifteen|sixteen|seventeen|eighteen|nineteen)"
    # Not a count when it describes size: "2-storey", "3 bed", "three-bedroom".
    r"(?![- ]?(?:storey|stor|bed|bedroom|sq|m2|m²|metre))"
)
# Words allowed between the number and the home word: "no.", "(24)", "new", "residential",
# adjectives such as "2-storey", "semi-detached", "three-bed".
_FILLER = (
    r"(?:\s*(?:no\.?|nos\.?|number|\(\s*\d+\s*\)|new|additional|residential|own[- ]door|"
    r"build[- ]to[- ]rent|btr|social|affordable|[\w-]*storey|semi[- ]detached|detached|"
    r"terraced|end[- ]of[- ]terrace|[\w-]*bed(?:room)?(?:ed)?|x|of))*\s*"
)
_PART_WORDS = (
    r"(?P<part>houses?|dwelling[- ]?houses?|apartments?|duplex(?:es)?|townhouses?|"
    r"maisonettes?|bungalows?)"
)
_TOTAL_WORDS = (
    r"(?P<total>residential units?|dwelling units?|dwellings?|homes?|housing units?|units?)"
)
_BEDS = r"(?P<beds>(?:student )?bed[- ]?spaces?|student beds?)"

MENTION = re.compile(rf"\b{_NUM}\b{_FILLER}(?:{_PART_WORDS}|{_TOTAL_WORDS}|{_BEDS})\b", re.I)
DEMOLITION = re.compile(r"demoli", re.I)
BUILD_VERBS = re.compile(r"construct|erect|build|provi|develop|comprising|consisting|includ", re.I)
NON_RESIDENTIAL_BEFORE_UNITS = re.compile(
    r"(retail|commercial|office|industrial|warehouse|storage|enterprise|hotel|student|"
    r"creche|medical|light|business|employment|car|parking|plant|ESB|bin)\W*(?:\w+\W+){0,2}$",
    re.I,
)
NON_RESIDENTIAL_AFTER_UNITS = re.compile(
    r"^\W*(?:\w+\W+){0,2}(retail|commercial|office|industrial|warehouse|storage|enterprise|"
    r"creche|medical|light industrial|business|employment)",
    re.I,
)
SINGLE_HOME = re.compile(
    r"(construct|erect|build|provi)\w*\s+(?:of\s+)?(?:a|one)\s+(?:new\s+)?"
    r"(?:[\w-]+\s+){0,3}(dwelling|house|bungalow|home)\b",
    re.I,
)


def _to_int(token: str) -> int:
    token = token.lower().replace("-", " ")
    if token.isdigit():
        return int(token)
    parts = token.split()
    return sum(_WORDS[p] for p in parts)


@dataclass(frozen=True)
class ParsedUnits:
    units: int | None
    parts: dict[str, int] = field(default_factory=dict)
    stated_total: int | None = None
    student_beds: int | None = None
    method: str = "none"


def parse_units(description: object) -> ParsedUnits:
    if description is None or (isinstance(description, float) and pd.isna(description)):
        return ParsedUnits(None)
    text = str(description)
    parts: dict[str, int] = {}
    totals: list[int] = []
    beds: list[int] = []
    for m in MENTION.finditer(text):
        before = text[max(0, m.start() - 80) : m.start()]
        # Skip mentions inside a demolition clause ("demolition of 2 no. houses and ...").
        last_demo = max((d.end() for d in DEMOLITION.finditer(before)), default=-1)
        last_build = max((b.end() for b in BUILD_VERBS.finditer(before)), default=-1)
        if last_demo > last_build:
            continue
        n = _to_int(m.group("num"))
        if n == 0 or n > 5000:
            continue
        if m.group("beds"):
            beds.append(n)
        elif m.group("part"):
            key = re.sub(r"dwelling[- ]?house", "house", m.group("part").lower()).rstrip("s")
            key = "duplex" if key.startswith("duplex") else key
            parts[key] = parts.get(key, 0) + n
        else:
            word = m.group("total").lower()
            lead = text[max(0, m.start() - 40) : m.end() - len(word)]
            tail = text[m.end() : m.end() + 40]
            if word.startswith("unit") and (
                NON_RESIDENTIAL_BEFORE_UNITS.search(lead)
                or NON_RESIDENTIAL_AFTER_UNITS.search(tail)
            ):
                continue
            totals.append(n)
    student_beds = sum(beds) if beds else None
    part_sum = sum(parts.values())
    stated = max(totals) if totals else None
    if stated is None and part_sum == 0:
        if SINGLE_HOME.search(text):
            return ParsedUnits(1, {}, None, student_beds, "single")
        return ParsedUnits(None, {}, None, student_beds, "none")
    if stated is not None and stated >= part_sum:
        return ParsedUnits(stated, parts, stated, student_beds, "stated_total")
    return ParsedUnits(part_sum, parts, stated, student_beds, "sum_of_parts")


def units_series(descriptions: pd.Series) -> pd.Series:
    """Parsed home count per row (nullable integer)."""
    return descriptions.map(lambda d: parse_units(d).units).astype("Int64")


def best_units(field_units: pd.Series, descriptions: pd.Series) -> pd.DataFrame:
    """Use the council's own count when filled (>0), else the parsed count."""
    field_ok = (field_units.notna() & (field_units > 0)).fillna(False).astype(bool)
    parsed = pd.Series(pd.NA, index=field_units.index, dtype="Int64")
    if (~field_ok).any():  # parse only where the council left it blank
        parsed.loc[~field_ok] = units_series(descriptions.loc[~field_ok])
    units = field_units.astype("Int64").where(field_ok, parsed).astype("Int64")
    source = pd.Series("parsed", index=field_units.index, dtype="string")
    source = source.where(~field_ok, "field")
    source = source.where(units.notna(), "missing")
    return pd.DataFrame({"units": units, "units_source": source})
