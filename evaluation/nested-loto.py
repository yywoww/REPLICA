"""Reuse RQ1 out-of-fold predictions and select k separately inside each outer training set."""
import argparse
import json
import sys
from pathlib import Path
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'analysis'))
from protocol import COLS, cv, load, metrics, model, select_k
from split_policy import assign_folds


def exclude_people(train, held):
    people = set(held.loc[held.controller == 'human', 'participant_id'])
    return train[~((train.controller == 'human') & train.participant_id.isin(people))].copy()


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--features', required=True)
    p.add_argument('--out', type=Path, required=True)
    p.add_argument('--rq1', type=Path, required=True)
    p.add_argument('--trees', type=int, default=300)
    a = p.parse_args()
    out = a.out
    data = load(a.features, out)
    if (out/'folds.csv').read_bytes() != (a.rq1/'folds.csv').read_bytes():
        raise ValueError('RQ1 run and fold assignments do not match')
    metadata = json.loads((a.rq1/'protocol.json').read_text())
    if metadata['experiment'] != 'rq1' or metadata['trees'] != a.trees:
        raise ValueError('Use the corresponding RQ1 experiment and tree count')
    seen = pd.read_csv(a.rq1/'seen-tasks.csv')
    results, predictions, status, inner = [], [], [], []
    for app, frame in data.groupby('app'):
        if len(seen[seen.app == app]) != 10:
            status.append(dict(app=app, task='all', status='seen_threshold_not_reached'))
        for task in sorted(frame.composite_task_id.unique()):
            held = frame[frame.composite_task_id == task]
            train = exclude_people(frame[frame.composite_task_id != task], held)
            human = train[(train.window_k == 1) & (train.controller == 'human')]
            if human.participant_id.nunique() < 5:
                status.append(dict(app=app, task=task, status='insufficient_training_participants'))
                continue
            train = assign_folds(train)
            scores = {}
            for k, rows in train.groupby('window_k'):
                folds, _ = cv(rows, COLS, a.trees)
                scores[int(k)] = folds.macro_f1.mean()
                inner.append(folds.assign(app=app, task=task, k=k, fold=folds.index))
            k = select_k(scores)
            if k is None:
                status.append(dict(app=app, task=task, status='inner_threshold_not_reached'))
                continue
            fit, test = train[train.window_k == k], held[held.window_k == k]
            clf = model(a.trees).fit(fit[COLS], fit.controller)
            guesses = clf.predict(test[COLS])
            results.append(dict(app=app, task=task, k=k, inner_scores=json.dumps(scores),
                                training=len(fit), samples=len(test), **metrics(test.controller,guesses)))
            for r, guess in zip(test.itertuples(), guesses):
                predictions.append(dict(app=app, task=task, k=k, run=r.composite_run_id,
                                        actual=r.controller, predicted=guess))
    unseen = pd.DataFrame(results, columns=['app','task','k','inner_scores','training',
                                            'samples','macro_f1','accuracy'])
    unseen.to_csv(out/'task-results.csv', index=False)
    seen.to_csv(out/'seen-tasks.csv', index=False)
    pd.DataFrame(predictions, columns=['app','task','k','run','actual','predicted']).to_csv(
        out/'predictions.csv', index=False)
    pd.DataFrame(status, columns=['app','task','status']).to_csv(out/'unavailable-settings.csv',index=False)
    if inner:
        pd.concat(inner).to_csv(out/'inner-scores.csv',index=False)
    comparison = []
    for app in sorted(data.app.unique()):
        pair = dict(app=app)
        for tag, table in [('seen',seen), ('unseen',unseen)]:
            rows = table[table.app == app]
            pair[tag+'_tasks'] = len(rows)
            pair[tag+'_macro_f1'] = rows.macro_f1.mean() if len(rows) == 10 else None
        comparison.append(pair)
    summary = pd.DataFrame(comparison)
    if not status:
        summary.loc[len(summary)] = ['mean',10,summary.seen_macro_f1.mean(),10,summary.unseen_macro_f1.mean()]
    summary.to_csv(out/'seen-unseen.csv',index=False)
    print(summary.to_string(index=False))


if __name__ == '__main__':
    main()
