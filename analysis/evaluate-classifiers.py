#!/usr/bin/env python3
"""Paper-aligned per-application, per-prefix grouped cross-validation."""

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.ensemble import ExtraTreesClassifier, RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, f1_score
from sklearn.model_selection import StratifiedGroupKFold
from sklearn.neighbors import KNeighborsClassifier
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.svm import LinearSVC


FEATURE_PREFIXES = ("op_", "time_", "space_", "seq_", "recovery_")


def parse_args():
    parser = argparse.ArgumentParser()
    parser.add_argument("--features", required=True, help="composite-window-features.csv")
    parser.add_argument("--out", required=True)
    parser.add_argument("--folds", type=int, default=5)
    parser.add_argument("--seed", type=int, default=20260823)
    return parser.parse_args()


def classifiers(seed):
    return {
        "extra_trees": ExtraTreesClassifier(n_estimators=300, random_state=seed, n_jobs=-1,
                                             class_weight="balanced"),
        "random_forest": RandomForestClassifier(n_estimators=300, random_state=seed, n_jobs=-1,
                                                 class_weight="balanced"),
        "logistic_regression": make_pipeline(StandardScaler(), LogisticRegression(max_iter=5000,
                                                                                   class_weight="balanced")),
        "linear_svm": make_pipeline(StandardScaler(), LinearSVC(class_weight="balanced", random_state=seed)),
        "knn": make_pipeline(StandardScaler(), KNeighborsClassifier(n_neighbors=5)),
    }


def main():
    args = parse_args()
    original = pd.read_csv(args.features)
    feature_columns = [column for column in original if column.startswith(FEATURE_PREFIXES)]
    results = []
    predictions = []

    for app in sorted(original["app"].unique()):
        for prefix_k in sorted(original["window_k"].unique()):
            real = original[(original["app"] == app) & (original["window_k"] == prefix_k)].copy()
            groups = real["composite_run_id"].astype(str)
            labels = real["controller"].astype(str)
            splitter = StratifiedGroupKFold(n_splits=args.folds, shuffle=True, random_state=args.seed)

            for model_name, model in classifiers(args.seed).items():
                fold_scores = []
                fold_accuracies = []
                for fold, (train_index, test_index) in enumerate(splitter.split(real, labels, groups)):
                    test = real.iloc[test_index]
                    test_groups = set(test["composite_run_id"].astype(str))
                    train_groups = set(real.iloc[train_index]["composite_run_id"].astype(str))
                    train = real.iloc[train_index].copy()
                    assert train_groups.isdisjoint(test_groups), "run leakage between training and test folds"
                    assert set(train["composite_run_id"].astype(str)).isdisjoint(test_groups), "run leakage"

                    train_x = train[feature_columns].replace([np.inf, -np.inf], np.nan).fillna(0.0)
                    test_x = test[feature_columns].replace([np.inf, -np.inf], np.nan).fillna(0.0)
                    train_y = train["controller"].astype(str)
                    test_y = test["controller"].astype(str)
                    model.fit(train_x, train_y)
                    predicted = model.predict(test_x)
                    macro_f1 = f1_score(test_y, predicted, average="macro", zero_division=0)
                    accuracy = accuracy_score(test_y, predicted)
                    fold_scores.append(macro_f1)
                    fold_accuracies.append(accuracy)
                    for row, actual, estimate in zip(test.to_dict("records"), test_y, predicted):
                        predictions.append({"app": app, "k": int(prefix_k), "classifier": model_name,
                                            "fold": fold, "composite_task_id": row["composite_task_id"],
                                            "composite_run_id": row["composite_run_id"],
                                            "actual": actual, "predicted": estimate})
                results.append({"app": app, "k": int(prefix_k), "classifier": model_name,
                                "macro_f1_mean": float(np.mean(fold_scores)),
                                "macro_f1_std": float(np.std(fold_scores, ddof=1)),
                                "accuracy_mean": float(np.mean(fold_accuracies)),
                                "accuracy_std": float(np.std(fold_accuracies, ddof=1)),
                                "folds": args.folds, "real_test_rows": len(real)})

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(results).to_csv(out / "classifier-results.csv", index=False)
    pd.DataFrame(predictions).to_csv(out / "fold-predictions.csv", index=False)
    (out / "protocol.json").write_text(json.dumps({
        "split": "StratifiedGroupKFold by composite run within each application and prefix",
        "test": "real trajectories only",
        "data": "independently collected real runs only; no synthetic perturbation",
        "scaling": "StandardScaler fitted inside each training fold for LR, Linear SVM, and kNN",
        "classifiers": list(classifiers(args.seed)),
        "folds": args.folds,
        "feature_count": len(feature_columns),
    }, indent=2) + "\n")
    print(pd.DataFrame(results).to_string(index=False))


if __name__ == "__main__":
    main()
