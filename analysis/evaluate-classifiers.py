#!/usr/bin/env python3
"""Per-application, per-prefix grouped cross-validation."""

import argparse
from pathlib import Path

import pandas as pd
from sklearn.ensemble import ExtraTreesClassifier, RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.neighbors import KNeighborsClassifier
from sklearn.pipeline import make_pipeline
from scipy.sparse import csr_matrix
from sklearn.preprocessing import StandardScaler, FunctionTransformer
from sklearn.svm import LinearSVC
from protocol import cv, load, COLS
from split_policy import SEED


def parse_args():
    parser = argparse.ArgumentParser()
    parser.add_argument("--features", required=True, help="composite-window-features.csv")
    parser.add_argument("--out", required=True)
    parser.add_argument("--trees", type=int, default=300)
    return parser.parse_args()


def classifiers(seed, trees):
    return {
        "extra_trees": ExtraTreesClassifier(n_estimators=trees, random_state=seed, n_jobs=1,
                                             class_weight="balanced"),
        "random_forest": RandomForestClassifier(n_estimators=trees, random_state=seed, n_jobs=1,
                                                 class_weight="balanced"),
        "logistic_regression": make_pipeline(StandardScaler(), FunctionTransformer(csr_matrix),
                        LogisticRegression(max_iter=5000, class_weight='balanced')),
        "linear_svm": make_pipeline(StandardScaler(), FunctionTransformer(csr_matrix),
                        LinearSVC(class_weight='balanced', random_state=seed)),
        "knn": make_pipeline(StandardScaler(), FunctionTransformer(csr_matrix),
                        KNeighborsClassifier(n_neighbors=5)),
    }


def main():
    args = parse_args()
    out = Path(args.out)
    data = load(args.features, out)
    results, predictions = [], []
    candidates = classifiers(SEED, args.trees)
    for (app,k), frame in data.groupby(['app','window_k']):
        for name, model in candidates.items():
            scores, pred = cv(frame, COLS, estimator=model)
            predictions.append(pred.assign(classifier=name).rename(
                columns={'run':'composite_run_id','task':'composite_task_id'}))
            results.append(dict(app=app, k=k, classifier=name,
                                macro_f1_mean=scores.macro_f1.mean(), accuracy_mean=scores.accuracy.mean(),
                                macro_f1_std=scores.macro_f1.std(), accuracy_std=scores.accuracy.std(),
                                folds=len(scores), real_test_rows=len(pred)))
    table = pd.DataFrame(results)
    table.to_csv(out/'classifier-results.csv', index=False)
    pd.concat(predictions).to_csv(out/'fold-predictions.csv', index=False)
    means = table.groupby('classifier').agg(macro_f1=('macro_f1_mean','mean'),
        accuracy=('accuracy_mean','mean'), configurations=('k','size'))
    means.to_csv(out/'classifier-averages.csv')
    print(means.to_string())


if __name__ == '__main__':
    main()
