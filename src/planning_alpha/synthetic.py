"""Realistic SYNTHETIC planning data, for tests and the demo build only.

It has the same columns and types as a real snapshot, and known patterns (council effects,
local refusal clusters, scheme size, flood and heritage flags, a post-2025 regime change,
further-information delays, appeals) so models can be tested end to end before real data
arrives. Nothing here describes a real application. Every artefact built from it is labelled
"synthetic".
"""

from __future__ import annotations

import numpy as np
import pandas as pd

SNAPSHOT = pd.Timestamp("2026-12-07", tz="UTC")
REFORM = pd.Timestamp("2025-06-18", tz="UTC")

# (name, ITM centre x, y, spread m, base refusal logit, fills unit field?)
COUNCILS = [
    ("Dublin City Council", 715_500, 734_500, 4_000, -0.9, True),
    ("South Dublin County Council", 706_000, 728_000, 5_000, -1.2, True),
    ("Fingal County Council", 712_000, 748_000, 7_000, -1.1, True),
    ("Dun Laoghaire Rathdown County Council", 721_000, 725_000, 4_000, -1.0, False),
    ("Kildare County Council", 685_000, 720_000, 12_000, -1.4, True),
    ("Meath County Council", 690_000, 765_000, 14_000, -1.3, True),
    ("Wicklow County Council", 725_000, 705_000, 10_000, -1.2, True),
    ("Cork City Council", 567_000, 571_000, 4_000, -1.1, True),
]

GRANT_WORDS = ["GRANT PERMISSION", "Conditional", "GRANT PERMISSION AND RETENTION PERMISSION"]
REFUSE_WORDS = ["REFUSE PERMISSION", "Refused", "REFUSE RETENTION PERMISSION"]


def _zone_effect(x: np.ndarray, y: np.ndarray, rng_seed: int = 11) -> np.ndarray:
    """Smooth local 'hostility' surface: some 2 km cells refuse far more often."""
    rng = np.random.default_rng(rng_seed)
    table = rng.normal(0, 0.9, size=(400, 400))
    return np.asarray(table[(x // 2000).astype(int) % 400, (y // 2000).astype(int) % 400])


def _ms(ts: pd.Series) -> pd.Series:
    return pd.to_datetime(ts, utc=True).dt.as_unit("ms")


def make_planning(n: int = 3000, seed: int = 7) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(COUNCILS), n)
    council = np.array([COUNCILS[i][0] for i in idx], dtype=object)
    cx = np.array([COUNCILS[i][1] for i in idx], float)
    cy = np.array([COUNCILS[i][2] for i in idx], float)
    spread = np.array([COUNCILS[i][3] for i in idx], float)
    base = np.array([COUNCILS[i][4] for i in idx], float)
    fills = np.array([COUNCILS[i][5] for i in idx], bool)
    x = cx + rng.normal(0, 1, n) * spread * 0.5
    y = cy + rng.normal(0, 1, n) * spread * 0.5
    start, end = pd.Timestamp("2016-03-01", tz="UTC"), pd.Timestamp("2026-11-15", tz="UTC")
    received = start + pd.to_timedelta(rng.uniform(0, (end - start).days, n), unit="D")
    received = pd.Series(received).dt.floor("D")
    units = np.clip(np.round(np.exp(rng.normal(np.log(30), 0.8, n))), 10, 600).astype(int)
    flood = rng.random(n) < 0.10
    protected = rng.random(n) < 0.08
    apartments = rng.random(n) < 0.6
    btr = apartments & (rng.random(n) < 0.15)
    demolition = rng.random(n) < 0.2
    post = (received >= REFORM).to_numpy()
    zone = _zone_effect(x, y)
    logit = (
        base
        + 0.6 * np.log(units / 30)
        + 1.2 * zone
        + 1.6 * flood
        + 1.4 * protected
        + 0.5 * btr
        - 0.5 * post
        + rng.normal(0, 0.3, n)
    )
    refused = rng.random(n) < 1 / (1 + np.exp(-logit))
    kind = np.where(
        rng.random(n) < 0.05, "withdrawn", np.where(rng.random(n) < 0.02, "invalid", "decided")
    )
    fi = rng.random(n) < np.clip(0.2 + 0.15 * np.log(units / 10), 0.1, 0.9)
    slow = np.array([1.4 if COUNCILS[i][0].startswith("Dublin City") else 1.0 for i in idx])
    council_days = (56 + fi * rng.integers(60, 200, n)) * slow + rng.integers(0, 30, n)
    decision = received + pd.to_timedelta(council_days, unit="D")
    appealed = (kind == "decided") & (rng.random(n) < np.where(refused, 0.35, 0.15))
    appeal_days = np.where(post, rng.integers(120, 250, n), rng.integers(150, 420, n))
    appeal_date = decision + pd.to_timedelta(appeal_days, unit="D")
    reverse = rng.random(n) < 0.15
    final_refused = np.where(appealed & reverse, ~refused, refused)

    def text(i: int) -> str:
        noun = "apartments" if apartments[i] else "houses"
        parts = []
        if demolition[i]:
            parts.append("Demolition of existing 2 no. houses and")
        parts.append(f"construction of {units[i]} no. {noun}")
        if btr[i]:
            parts.append("as a build to rent scheme")
        if protected[i]:
            parts.append("within the curtilage of a Protected Structure")
        if flood[i]:
            parts.append("with flood mitigation works")
        return " ".join(parts)

    decision_text = np.array(
        [(REFUSE_WORDS if refused[i] else GRANT_WORDS)[i % 3] for i in range(n)], dtype=object
    )
    decision_text = np.where(kind == "withdrawn", "APPLICATION WITHDRAWN", decision_text)
    decision_text = np.where(kind == "invalid", "APPLICATION DECLARED INVALID", decision_text)
    pending = decision > SNAPSHOT
    decision_text = (
        pd.Series(decision_text, dtype="string")
        .where(~(pending & (kind == "decided")))
        .to_numpy(dtype=object)
    )
    appeal_text = np.where(final_refused, "Refuse permission", "Grant permission with conditions")
    appeal_open = appealed & (appeal_date > SNAPSHOT)

    df = pd.DataFrame(
        {
            "OBJECTID": pd.array(np.arange(1, n + 1), dtype="Int64"),
            "PlanningAuthority": pd.array(council, dtype="string"),
            "ApplicationNumber": pd.array([f"SYN{i:06d}" for i in range(n)], dtype="string"),
            "DevelopmentDescription": pd.array([text(i) for i in range(n)], dtype="string"),
            "ITMEasting": x.round(1),
            "ITMNorthing": y.round(1),
            "Decision": pd.array(decision_text, dtype="string"),
            "NumResidentialUnits": pd.array(np.where(fills, units, 0), dtype="Int64"),
            "FloorArea": (units * 85.0).round(0),
            "AreaofSite": (units / rng.uniform(40, 150, n)).round(3),
            "ReceivedDate": _ms(received),
            "DecisionDate": _ms(decision.where((kind == "decided") & ~pending)),
            "WithdrawnDate": _ms(
                (received + pd.to_timedelta(40, unit="D")).where(kind == "withdrawn")
            ),
            "GrantDate": _ms(pd.Series(pd.NaT, index=range(n))),
            "ExpiryDate": _ms(pd.Series(pd.NaT, index=range(n))),
            "AppealRefNumber": pd.Series(
                [f"ABP-{300000 + i}-2x" for i in range(n)], dtype="string"
            ).where(appealed & ~pending),
            "AppealDecision": pd.Series(appeal_text, dtype="string").where(
                appealed & ~pending & ~appeal_open
            ),
            "AppealDecisionDate": _ms(appeal_date.where(appealed & ~pending & ~appeal_open)),
            "FIRequestDate": _ms((received + pd.to_timedelta(50, unit="D")).where(fi)),
            "FIRecDate": _ms((received + pd.to_timedelta(110, unit="D")).where(fi)),
            "SiteId": pd.array(
                [f"S{int(a // 25)}_{int(b // 25)}" for a, b in zip(x, y, strict=True)],
                dtype="string",
            ),
        }
    )
    return df


def make_shd(n: int = 150, seed: int = 13) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    dublin = COUNCILS[:4]
    idx = rng.integers(0, len(dublin), n)
    x = np.array([dublin[i][1] for i in idx]) + rng.normal(0, 4000, n)
    y = np.array([dublin[i][2] for i in idx]) + rng.normal(0, 4000, n)
    units = rng.integers(100, 700, n)
    lodged = pd.Timestamp("2017-08-01", tz="UTC") + pd.to_timedelta(rng.uniform(0, 1550, n), "D")
    refused = rng.random(n) < 1 / (1 + np.exp(-(-0.8 + _zone_effect(x, y))))
    return pd.DataFrame(
        {
            "OBJECTID": pd.array(np.arange(1, n + 1), dtype="Int64"),
            "ABPCASEID": pd.array([f"TA06S.{305000 + i}" for i in range(n)], dtype="string"),
            "DEVDESC": pd.array(
                [f"{u} no. Build to Rent apartments in blocks up to 8 storeys" for u in units],
                dtype="string",
            ),
            "LODGEDON": _ms(pd.Series(lodged).dt.floor("D")),
            "DECISION": pd.array(
                np.where(refused, "Refuse permission", "Grant permission"), dtype="string"
            ),
            "DECIDED_ON": _ms(pd.Series(lodged + pd.to_timedelta(rng.integers(112, 140, n), "D"))),
            "PLANINGATY": pd.array([dublin[i][0] for i in idx], dtype="string"),
            "itm_x": x,
            "itm_y": y,
        }
    )
