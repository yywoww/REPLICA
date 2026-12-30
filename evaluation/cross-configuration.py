"""Evaluate one new execution per task and agent with frozen k=5 models."""
import argparse
from pathlib import Path
import sys
import joblib
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'analysis'))
from protocol import COLS, LABELS, metrics, read_table
from validate_executions import APPS, TASKS, source_ids, digest

AGENTS = LABELS[1:]


def check_external(data, known):
    expected = {(app, task, agent) for app, task in TASKS for agent in AGENTS}
    if len(data) != len(expected) or set(zip(data.app, data.composite_task_id, data.controller)) != expected:
        raise ValueError('Expected one new trace per application, task and agent (150 total)')
    if (not data.window_k.eq(5).all() or not data.observed_actions.eq(5).all()
            or not data.decision_model.str.lower().eq('qwen3.8-flash').all()
            or data.duplicated(['app','composite_run_id']).any()):
        raise ValueError('Expected unique Qwen3.8-Flash executions with five observed interactions')
    used = set(known)
    for row in data.itertuples():
        ids = [digest(s) for s in source_ids(row)]
        if len(set(ids)) != len(ids) or used.intersection(ids):
            raise ValueError('Source runs must be new and disjoint')
        used.update(ids)


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--features', required=True)
    p.add_argument('--models', type=Path, required=True)
    p.add_argument('--out', type=Path, required=True)
    a = p.parse_args()
    data = read_table(a.features)
    packages = {}
    known = set()
    for app in sorted(APPS):
        package = joblib.load(a.models/f'{app}-k5.joblib')
        if (package['app'] != app or package['k'] != 5 or package['feature_columns'] != COLS
                or set(package['model'].classes_) != set(LABELS)):
            raise ValueError('Expected a four-class k=5 model for this application')
        packages[app] = package
        if not package.get('training_source_hashes'):
            raise ValueError('Missing training source digests')
        known.update(package['training_source_hashes'])
    check_external(data, known)
    predictions, scores = [], []
    for app, test in data.groupby('app'):
        guesses = packages[app]['model'].predict(test[COLS].to_numpy(float))
        scores.append(dict(app=app, **metrics(test.controller, guesses, AGENTS)))
        for row, guess in zip(test.itertuples(), guesses):
            predictions.append(dict(app=app, task=row.composite_task_id, run=row.composite_run_id,
                                    actual=row.controller, predicted=guess))
    summary = pd.DataFrame(scores)
    summary.loc[len(summary)] = ['mean',summary.macro_f1.mean(),summary.accuracy.mean()]
    a.out.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(predictions).to_csv(a.out/'predictions.csv',index=False)
    summary.to_csv(a.out/'summary.csv',index=False)
    print(summary.to_string(index=False))


if __name__ == '__main__':
    main()
