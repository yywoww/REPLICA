"""Identification, feature ablations and simple baselines on shared folds."""
import argparse
import json
import sys
from pathlib import Path

import pandas as pd
from sklearn.metrics import classification_report, confusion_matrix

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'analysis'))
from protocol import COLS, GROUPS, LABELS, baselines, cv, load, metrics, select_k, source_sets
from split_policy import FOLDS
from validate_executions import APPS


def eta_squared(train, columns):
    x = train[columns]
    total = ((x - x.mean()) ** 2).sum()
    between = sum(len(t) * (t[columns].mean() - x.mean()) ** 2
                  for _, t in train.groupby('controller'))
    return between.div(total.where(total > 0)).fillna(0.0)


def characterize(rows, group, fold):
    fields = [c for c in COLS if c.startswith(group + '_')]
    held_out = rows.fold.eq(fold)
    effects = eta_squared(rows.loc[~held_out], fields)
    feature = effects.idxmax()
    test = rows.loc[held_out]
    return [
        dict(app=row.app, k=row.window_k, fold=fold, run=row.composite_run_id,
             controller=row.controller, group=group, feature=feature,
             training_eta_squared=effects[feature], value=value)
        for row, value in zip(test.itertuples(), test[feature])
    ]


def security(pred, out):
    p = pred[pred.k == 5]
    rates = []
    groups = list(p.groupby('app'))
    if set(p.app) == APPS:
        groups.append(('all', p))
    for app, rows in groups:
        cm = confusion_matrix(rows.actual, rows.predicted, labels=LABELS)
        report = classification_report(rows.actual, rows.predicted, labels=LABELS,
                                       output_dict=True, zero_division=0)
        table = pd.DataFrame(cm, index=LABELS, columns=LABELS)
        for name in ('precision', 'recall'):
            table[name] = [report[c][name] for c in LABELS]
        table.to_csv(out / f'{app}-k5-confusion.csv', index_label='actual')
        rates.append(dict(app=app, human_fpr=cm[0,1:].sum()/cm[0].sum(),
                          agent_fnr=cm[1:,0].sum()/cm[1:].sum(), samples=len(rows)))
    pd.DataFrame(rates).to_csv(out/'human-agent-errors.csv', index=False)


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--experiment', choices=['rq1','ablation','baselines','rq2'], required=True)
    p.add_argument('--features', type=Path, required=True)
    p.add_argument('--out', type=Path, required=True)
    p.add_argument('--trees', type=int, default=300)
    p.add_argument('--figure5-fold', type=int, choices=range(FOLDS), default=0,
                   help='Held-out fold for feature characterization (default: 0)')
    args = p.parse_args()
    out = args.out
    data = load(args.features, out)
    summary, predictions, selected, drops, distributions, folds = [], [], [], [], [], []
    field_sets = {'all': COLS, **source_sets(), **baselines()}
    for group in GROUPS:
        field_sets['without_' + group] = [c for c in COLS if not c.startswith(group + '_')]
    (out/'feature-sets.json').write_text(json.dumps(field_sets, indent=2)+'\n')

    def evaluate(rows, name, binary=False):
        score, pred = cv(rows, field_sets[name], args.trees, binary=binary)
        meta = dict(app=rows.app.iloc[0], k=int(rows.window_k.iloc[0]),
                    representation=name, problem='binary' if binary else 'four_class')
        predictions.append(pred.assign(representation=name, problem=meta['problem']))
        folds.append(score.assign(**meta, fold=score.index))
        summary.append(dict(**meta, **score.mean().to_dict(), samples=len(pred)))
        return score.macro_f1.mean()

    for app, frame in data.groupby('app'):
        full = {}
        if args.experiment != 'baselines':
            for k, rows in frame.groupby('window_k'):
                full[int(k)] = evaluate(rows,'all')
            k = select_k(full)
            selected.append(dict(app=app, k=k, macro_f1=full.get(k),
                                 status='selected' if k else 'threshold_not_reached'))
            if k and args.experiment in ('ablation','rq2'):
                rows = frame[frame.window_k == k]
                changes = {}
                for group in GROUPS:
                    reduced = evaluate(rows, 'without_' + group)
                    changes[group] = 100 * (full[k] - reduced)
                    drops.append(dict(app=app, k=k, group=group, full=full[k],
                                      reduced=reduced, decrease_pp=changes[group]))
                distributions.extend(characterize(rows, max(changes, key=changes.get),
                                                   args.figure5_fold))
        five = frame[frame.window_k == 5]
        if args.experiment in ('ablation','rq2'):
            for name in source_sets():
                evaluate(five, name)
        if args.experiment in ('baselines','rq2'):
            if args.experiment == 'baselines':
                evaluate(five, 'all')
            for name in baselines():
                evaluate(five, name)
            for name in ['all', *baselines()]:
                evaluate(five, name, binary=True)

    pred = pd.concat(predictions, ignore_index=True)
    pred.to_csv(out/'predictions.csv', index=False)
    pd.concat(folds).to_csv(out/'fold-metrics.csv', index=False)
    table = pd.DataFrame(summary)
    table.to_csv(out/'summary.csv', index=False)
    cols = [c for c in ['macro_f1','accuracy','agent_f1'] if c in table]
    means = table[table.k == 5].groupby(['problem','representation'])
    avg = means[cols].mean()
    avg['applications'] = means.app.nunique()
    avg.to_csv(out/'k5-averages.csv')
    if selected:
        sel = pd.DataFrame(selected)
        sel.to_csv(out/'selected-k.csv', index=False)
        if sel.k.notna().all():
            sel[['k','macro_f1']].mean().to_frame('mean').to_csv(out/'selected-means.csv')
        if args.experiment == 'rq1':
            security(pred, out)
            per_task = []
            for s in sel.dropna().itertuples():
                frame = pred[(pred.app == s.app) & (pred.k == s.k)]
                for task, t in frame.groupby('task'):
                    per_task.append(dict(app=s.app, task=task, k=int(s.k), samples=len(t),
                                         **metrics(t.actual,t.predicted)))
            pd.DataFrame(per_task, columns=['app','task','k','samples','macro_f1','accuracy']).to_csv(
                out/'seen-tasks.csv', index=False)
    if args.experiment in ('ablation','rq2'):
        change = pd.DataFrame(drops, columns=['app','k','group','full','reduced','decrease_pp'])
        change.to_csv(out/'group-contributions.csv', index=False)
        if len(change) == len(selected)*len(GROUPS):
            change.groupby('group').decrease_pp.mean().to_csv(out/'mean-decrease-pp.csv')
        pd.DataFrame(distributions, columns=['app','k','fold','run','controller','group',
                     'feature','training_eta_squared','value']).to_csv(out/'held-out-features.csv', index=False)
    (out/'protocol.json').write_text(json.dumps(dict(trees=args.trees, folds=5,
        experiment=args.experiment, aggregation='mean of folds, then equal mean of applications',
        binary_positive='agent', threshold=.90, shared_participant_folds=True), indent=2)+'\n')
    print(avg.to_string())


if __name__ == '__main__':
    main()
