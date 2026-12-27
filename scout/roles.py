"""Give every player one of five roles.

Where EA FC lists a best position, that is used. The rest (about a fifth) are inferred from
playing statistics by a classifier whose out-of-fold accuracy is reported, and are marked "inferred".
"""

from __future__ import annotations

import pandas as pd
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, confusion_matrix
from sklearn.model_selection import GroupKFold, cross_val_predict
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from . import config as C


def assign_roles(df: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    df = df.copy()
    X = df[C.STYLE].copy()
    for tag in ("DF", "MF", "FW"):  # FBref's coarse position
        X["is_" + tag] = df.pos.fillna("").str.contains(tag).astype(float)
    known = df.role_label.notna()
    model = make_pipeline(SimpleImputer(strategy="median"), StandardScaler(),
                          LogisticRegression(alpha=2.0, max_iter=2000))
    # Grouped by player: both seasons of one player stay on the same side of the split.
    oof = cross_val_predict(model, X[known], df.role_label[known], groups=df.player_id[known],
                            cv=GroupKFold(5))
    model.fit(X[known], df.role_label[known])
    df["role"] = df.role_label
    if (~known).any():
        df.loc[~known, "role"] = model.predict(X[~known])
    df["role_source"] = known.map({True: "listed", False: "inferred"})
    labels = list(C.ROLES)
    return df, {
        "listed": int(known.sum()), "inferred": int((~known).sum()),
        "out_of_fold_accuracy": float(accuracy_score(df.role_label[known], oof)),
        "majority_class_accuracy": float(df.role_label[known].value_counts(normalize=True).max()),
        "labels": labels,
        "confusion": confusion_matrix(df.role_label[known], oof, labels=labels).tolist(),
    }
