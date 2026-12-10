"""Phase 3: chance that a residential scheme is approved (granted or split), at filing.

- Split by time: train on early years, choose and calibrate on the next year, test on the
  latest years. Never a random split: the real question is "does it predict the future?"
- Three candidates: logistic regression (the explainable baseline), gradient boosting, and a
  text-aware logistic regression that also reads the description (TF-IDF of words and word
  pairs). The one with the lower validation Brier score wins; the test set is touched once.
- Probabilities are calibrated (Platt scaling on the validation year).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import brier_score_loss, log_loss, roc_auc_score
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from planning_alpha.features.build import APPROVAL_FEATURES_CAT, APPROVAL_FEATURES_NUM

TRAIN_END = pd.Timestamp("2023-12-31 23:59", tz="UTC")
VALID_END = pd.Timestamp("2024-12-31 23:59", tz="UTC")

# Pass marks from the Production plan's testing standards.
MIN_AUC = 0.70
MAX_DECILE_GAP = 0.05
MIN_DECILE_ROWS = 30


def split_by_time(
    df: pd.DataFrame, train_end: pd.Timestamp = TRAIN_END, valid_end: pd.Timestamp = VALID_END
) -> tuple[pd.DataFrame, ...]:
    labelled = df[df["approved"].notna()]
    train = labelled[labelled["received"] <= train_end]
    valid = labelled[(labelled["received"] > train_end) & (labelled["received"] <= valid_end)]
    test = labelled[labelled["received"] > valid_end]
    return train, valid, test


def _preprocessor() -> ColumnTransformer:
    return ColumnTransformer(
        [
            ("cat", OneHotEncoder(handle_unknown="ignore", min_frequency=5), APPROVAL_FEATURES_CAT),
            (
                "num",
                Pipeline(
                    [("impute", SimpleImputer(strategy="median")), ("scale", StandardScaler())]
                ),
                APPROVAL_FEATURES_NUM,
            ),
        ]
    )


TABULAR = APPROVAL_FEATURES_CAT + APPROVAL_FEATURES_NUM
COLUMNS = {"logistic": TABULAR, "boosting": TABULAR, "text": [*TABULAR, "description"]}


def design(df: pd.DataFrame, name: str) -> pd.DataFrame:
    """The columns a candidate reads, with text made safe for the vectoriser."""
    x = df[COLUMNS[name]]
    if "description" in x:
        x = x.assign(description=x["description"].fillna("").astype(str))
    return x


def candidates() -> dict[str, Pipeline]:
    text = ColumnTransformer(
        [
            ("tab", _preprocessor(), TABULAR),
            (
                "txt",
                TfidfVectorizer(
                    ngram_range=(1, 2),
                    min_df=5,
                    max_features=40_000,
                    sublinear_tf=True,
                    strip_accents="unicode",
                ),
                "description",
            ),
        ]
    )
    return {
        "text": Pipeline([("pre", text), ("clf", LogisticRegression(C=0.25, max_iter=5000))]),
        "logistic": Pipeline(
            [("pre", _preprocessor()), ("clf", LogisticRegression(C=0.5, max_iter=5000))]
        ),
        "boosting": Pipeline(
            [
                ("pre", _preprocessor()),
                (
                    "clf",
                    HistGradientBoostingClassifier(
                        max_depth=3,
                        learning_rate=0.05,
                        max_iter=250,
                        l2_regularization=1.0,
                        min_samples_leaf=30,
                        random_state=0,
                    ),
                ),
            ]
        ),
    }


def _logit(p: np.ndarray) -> np.ndarray:
    p = np.clip(p, 1e-6, 1 - 1e-6)
    return np.asarray(np.log(p / (1 - p)), dtype=float)


@dataclass
class ApprovalModel:
    name: str
    pipeline: Pipeline
    calib_a: float = 1.0
    calib_b: float = 0.0
    medians: dict[str, float] = field(default_factory=dict)
    card: dict[str, Any] = field(default_factory=dict)

    def raw(self, df: pd.DataFrame) -> np.ndarray:
        return np.asarray(self.pipeline.predict_proba(design(df, self.name))[:, 1], dtype=float)

    def predict(self, df: pd.DataFrame) -> np.ndarray:
        z = self.calib_a * _logit(self.raw(df)) + self.calib_b
        return np.asarray(1 / (1 + np.exp(-z)), dtype=float)

    def explain(self, row: pd.DataFrame, top: int = 5) -> list[dict[str, Any]]:
        """What moves this site's probability: set each feature to the typical value and see
        how far the probability shifts. Works the same for both model types. One batched
        prediction for the site and all its what-ifs."""
        feats = [f for f in APPROVAL_FEATURES_NUM if f in self.medians]
        batch = pd.concat([row] * (len(feats) + 1), ignore_index=True)
        batch[feats] = batch[feats].astype("float64")
        for k, f in enumerate(feats, start=1):
            batch.loc[k, f] = self.medians[f]
        p = self.predict(batch)
        base = float(p[0])
        effects: list[dict[str, Any]] = [
            {
                "feature": f,
                "value": _num(row[f].iloc[0]),
                "typical": self.medians[f],
                "effect": round(base - float(p[k]), 4),
            }
            for k, f in enumerate(feats, start=1)
        ]
        effects.sort(key=lambda e: abs(float(e["effect"])), reverse=True)
        return effects[:top]


def _num(v: Any) -> float | None:
    try:
        return None if pd.isna(v) else float(v)
    except (TypeError, ValueError):
        return None


def calibration_table(y: np.ndarray, p: np.ndarray, bins: int = 10) -> list[dict[str, Any]]:
    edges = np.quantile(p, np.linspace(0, 1, bins + 1))
    edges[0], edges[-1] = -np.inf, np.inf
    idx = np.clip(np.searchsorted(edges, p, side="right") - 1, 0, bins - 1)
    out = []
    for b in range(bins):
        m = idx == b
        if m.sum():
            out.append(
                {
                    "bin": b + 1,
                    "rows": int(m.sum()),
                    "predicted": round(float(p[m].mean()), 4),
                    "actual": round(float(y[m].mean()), 4),
                }
            )
    return out


def metrics(y: np.ndarray, p: np.ndarray) -> dict[str, Any]:
    has_both = len(np.unique(y)) == 2
    table = calibration_table(y, p) if len(y) >= 10 else []
    gaps = [abs(r["predicted"] - r["actual"]) for r in table if r["rows"] >= MIN_DECILE_ROWS]
    return {
        "rows": len(y),
        "approval_rate": round(float(np.mean(y)), 4) if len(y) else None,
        "auc": round(float(roc_auc_score(y, p)), 4) if has_both else None,
        "brier": round(float(brier_score_loss(y, p)), 4) if len(y) else None,
        "log_loss": round(float(log_loss(y, p, labels=[0, 1])), 4) if len(y) else None,
        "max_decile_gap": round(max(gaps), 4) if gaps else None,
        "calibration": table,
    }


def _out_of_time(
    labelled: pd.DataFrame, name: str, folds: int = 4
) -> tuple[np.ndarray, np.ndarray]:
    """Predictions for each later block from a model fitted only on earlier blocks."""
    blocks = np.array_split(np.arange(len(labelled)), folds + 1)
    ps, ys = [], []
    for k in range(1, len(blocks)):
        past = labelled.iloc[np.concatenate(blocks[:k])]
        nxt = labelled.iloc[blocks[k]]
        if past["approved"].nunique() < 2 or len(nxt) == 0:
            continue
        pipe = candidates()[name].fit(design(past, name), past["approved"].astype(int))
        ps.append(pipe.predict_proba(design(nxt, name))[:, 1])
        ys.append(nxt["approved"].to_numpy().astype(int))
    if not ps:
        return np.array([]), np.array([])
    return np.concatenate(ps), np.concatenate(ys)


def train(
    features: pd.DataFrame,
    data_label: str = "real",
    train_end: pd.Timestamp = TRAIN_END,
    valid_end: pd.Timestamp = VALID_END,
) -> ApprovalModel:
    tr, va, te = split_by_time(features, train_end, valid_end)
    if min(len(tr), len(va)) < 50 or tr["approved"].nunique() < 2:
        raise ValueError(f"too few labelled rows: train {len(tr)}, valid {len(va)}")
    fitted: dict[str, Pipeline] = {}
    valid_scores: dict[str, dict[str, Any]] = {}
    for name, pipe in candidates().items():
        pipe.fit(design(tr, name), tr["approved"].astype(int))
        fitted[name] = pipe
        valid_scores[name] = metrics(
            va["approved"].to_numpy(), pipe.predict_proba(design(va, name))[:, 1]
        )
    best = min(valid_scores, key=lambda k: valid_scores[k]["brier"])

    model = ApprovalModel(
        best, fitted[best], medians={f: float(tr[f].median()) for f in APPROVAL_FEATURES_NUM}
    )
    calib = LogisticRegression(C=1e6, max_iter=1000)
    calib.fit(_logit(model.raw(va)).reshape(-1, 1), va["approved"].astype(int))
    model.calib_a, model.calib_b = float(calib.coef_[0][0]), float(calib.intercept_[0])

    test_metrics: dict[str, Any] = {}
    baseline_auc = None
    if len(te) >= 20:
        y = te["approved"].to_numpy()
        test_metrics = metrics(y, model.predict(te))
        base = ApprovalModel("logistic", fitted["logistic"])
        baseline_auc = metrics(y, base.raw(te))["auc"]
        test_metrics["by_council"] = {
            c: metrics(g["approved"].to_numpy(), model.predict(g))
            for c, g in te.groupby("council")
            if len(g) >= 30
        }
        test_metrics["post_reform"] = (
            metrics(
                te.loc[te["post_reform"] == 1, "approved"].to_numpy(),
                model.predict(te[te["post_reform"] == 1]),
            )
            if te["post_reform"].sum() >= 20
            else None
        )
        for v in test_metrics["by_council"].values():
            v.pop("calibration", None)
        if test_metrics.get("post_reform"):
            test_metrics["post_reform"].pop("calibration", None)

    auc = test_metrics.get("auc")
    gap = test_metrics.get("max_decile_gap")

    # Deploy: refit the chosen model on every labelled row (so recent years and the 2025
    # regime count), calibrated on out-of-time predictions from expanding-window refits.
    labelled = pd.concat([tr, va, te]).sort_values("received")
    oot_p, oot_y = _out_of_time(labelled, best)
    final = candidates()[best].fit(design(labelled, best), labelled["approved"].astype(int))
    evaluated = model
    model = ApprovalModel(best, final, medians=evaluated.medians)
    if len(oot_y) >= 50 and len(np.unique(oot_y)) == 2:
        calib = LogisticRegression(C=1e6, max_iter=1000)
        calib.fit(_logit(oot_p).reshape(-1, 1), oot_y)
        model.calib_a, model.calib_b = float(calib.coef_[0][0]), float(calib.intercept_[0])
    else:
        model.calib_a, model.calib_b = evaluated.calib_a, evaluated.calib_b
    model.card = {
        "model": "approval",
        "data": data_label,
        "chosen": best,
        "features": COLUMNS[best],
        "candidates": list(COLUMNS),
        "train": {"rows": len(tr), "to": str(train_end.date())},
        "valid": {
            "rows": len(va),
            "to": str(valid_end.date()),
            "scores": {
                k: {kk: vv for kk, vv in v.items() if kk != "calibration"}
                for k, v in valid_scores.items()
            },
        },
        "test": test_metrics,
        "baseline_test_auc": baseline_auc,
        "calibration": {
            "method": "platt on out-of-time predictions",
            "a": model.calib_a,
            "b": model.calib_b,
        },
        "final_fit": {"rows": len(labelled), "to": str(labelled["received"].max().date())},
        "gates": {
            "auc_at_least_0_70": None if auc is None else auc >= MIN_AUC,
            "beats_or_is_logistic_baseline": None
            if auc is None or baseline_auc is None
            else auc >= baseline_auc - 1e-9,
            "decile_gap_within_5_points": None if gap is None else gap <= MAX_DECILE_GAP,
        },
        "limits": [
            "Trained on applications with a final decision; withdrawn and invalid excluded.",
            "Features use only information known at filing.",
            "Approval includes split decisions.",
        ],
    }
    return model
