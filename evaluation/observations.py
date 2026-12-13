"""Task coverage, composite lengths and operator-balanced Action exposure."""
import argparse
import importlib.util
import json
import sys
from pathlib import Path
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'analysis'))
from protocol import read_table
from validate_executions import validate, source_ids, TASKS, LABELS

FIGURE6_ACTION_COUNTS = {'element': 4, 'openim': 2, 'litemall': 6, 'store-pos': 3, 'tokodon': 4}

spec = importlib.util.spec_from_file_location('exposure', ROOT/'analysis/analyze-action-feature-exposure.py')
exposure = importlib.util.module_from_spec(spec)
spec.loader.exec_module(exposure)


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--features', required=True)
    p.add_argument('--interactions', type=Path, required=True)
    p.add_argument('--out', type=Path, required=True)
    a = p.parse_args()
    df = read_table(a.features)
    validate(df)
    executions = df[df.window_k == 5]
    lookup = {}
    for r in executions.itertuples():
        for atom, source in zip(TASKS[r.app, r.composite_task_id], source_ids(r)):
            lookup[source] = (r.app, r.controller, atom, r.composite_run_id)
    records, seen, found = [], set(), set()
    with a.interactions.open() as handle:
        for line in handle:
            if not line.strip():
                continue
            row = json.loads(line)
            source = row['runId']
            if source not in lookup:
                continue
            app, operator, atom, run = lookup[source]
            if (app, operator, atom) != (row['app'],row['controller'],row['taskId']):
                raise ValueError('Atomic metadata mismatch')
            key = (source, row['interactionId'])
            if key in seen:
                raise ValueError('Duplicate interaction')
            seen.add(key)
            found.add(source)
            flags, _ = exposure.exposure(row)
            records.append(dict(app=app, controller=operator, run=run, action=row['action'], **flags))
    if found != set(lookup):
        raise ValueError('Missing selected atomic interactions')
    data = pd.DataFrame(records)
    lengths = data.groupby(['app','run']).size()
    if lengths.min() < 5:
        raise ValueError('Short composite')
    if 'available_interactions' in executions:
        for r in executions.itertuples():
            if lengths.loc[r.app,r.composite_run_id] != r.available_interactions:
                raise ValueError('Feature table and interaction counts differ')
    by = ['app','action','controller']
    groups = list(exposure.GROUPS)
    by_operator = data.groupby(by)
    counts = by_operator.size().rename('interactions')
    numerators = by_operator[groups].sum()
    operators = numerators.div(counts, axis=0).join(counts)
    operators = operators.join(numerators.add_prefix('exposed_'))
    by_action = operators.reset_index().groupby(['app','action'])
    rates = by_action[groups].mean()
    rates['interactions'] = by_action.interactions.sum()
    common = rates[by_action.size() == len(LABELS)].reset_index()
    common = common.sort_values(['app','interactions','action'], ascending=[True,False,True])
    rank = common.groupby('app').cumcount()
    figure6 = common[rank < common.app.map(FIGURE6_ACTION_COUNTS)]
    action_counts = counts.unstack('controller', fill_value=0).loc[:, list(LABELS)]
    action_counts['total'] = action_counts.sum(axis=1)
    coverage = []
    for app, rows in data.groupby('app'):
        catalog = json.loads((ROOT/'REPLICA system'/'applications'/app/'action-catalog.json').read_text())
        ids = {x['actionId'] for x in catalog['actions']}
        observed = set(rows.action)
        coverage.append(dict(app=app, observed=len(ids & observed), instrumented=len(ids),
                             coverage=len(ids & observed)/len(ids), uncatalogued=json.dumps(sorted(observed-ids))))
    a.out.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(coverage).to_csv(a.out/'coverage.csv', index=False)
    operators.to_csv(a.out/'operator-exposure.csv')
    common.to_csv(a.out/'four-operator-exposure.csv',index=False)
    figure6.to_csv(a.out/'figure6-exposure.csv', index=False)
    action_counts.to_csv(a.out/'action-instance-counts.csv')
    summary = dict(tasks=executions.composite_task_id.nunique(), traces=len(lengths),
                   mean_coverage=pd.DataFrame(coverage).coverage.mean(),
                   length_quartiles=lengths.quantile([.25,.5,.75]).tolist())
    (a.out/'task-statistics.json').write_text(json.dumps(summary,indent=2)+'\n')


if __name__ == '__main__':
    main()
