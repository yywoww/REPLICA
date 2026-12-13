"""Evaluate fixed gaps, randomized timing and continuous executions."""
import argparse
import copy
import csv
import importlib.util
import json
import sys
from collections import Counter, defaultdict
from itertools import groupby
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.metrics import confusion_matrix, precision_recall_fscore_support

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'analysis'))
from protocol import COLS, LABELS, metrics
from validate_executions import TASKS, digest

spec = importlib.util.spec_from_file_location(
    'composition', ROOT / 'analysis/build-composite-window-features.py')
composition = importlib.util.module_from_spec(spec)
spec.loader.exec_module(composition)
window = composition.WINDOW

AGENTS = LABELS[1:]
SELECTED = {'element': 2, 'openim': 3, 'litemall': 2, 'store-pos': 2, 'tokodon': 4}


def retime(interactions, *, fixed=None, amplitude=None, rng=None):
    """Shift complete blocks while preserving their internal timestamps."""
    rows = copy.deepcopy(interactions)
    if fixed is not None:
        blocks = [list(group) for _, group in groupby(rows, key=lambda row: row['runId'])]
    else:
        blocks = [[row] for row in rows]
    previous_end = None
    shifted_end = None
    for block in blocks:
        events = [event for row in block for event in row['inputs'] + [row['actionEvent']]]
        times = [window.numeric_time(event) for event in events]
        start, end = min(times), max(times)
        if previous_end is None:
            new_start = start
        else:
            gap = fixed if fixed is not None else max(
                0, start - previous_end + rng.uniform(-amplitude, amplitude))
            new_start = shifted_end + gap
        shift = new_start - start
        for event, at in zip(events, times):
            event['at'] = at + shift
        previous_end, shifted_end = end, end + shift
    return rows


def load_composites(args):
    index = composition.interaction_index(args.interactions)
    definitions = [dict(app=app, composite_task_id=task, source_tasks=atoms)
                   for (app, task), atoms in TASKS.items()]
    expected = {(app, agent, task, atom, 1) for (app, task), atoms in TASKS.items()
                for agent in AGENTS for atom in atoms}
    pairing = {}
    with args.run_pairing.open(newline='') as handle:
        for row in csv.DictReader(handle):
            key = (row['app'], row['controller'], row['composite_task_id'],
                   row['task_id'], int(row['round']))
            if key in pairing or row['decision_model'].strip().lower() != 'qwen3-vl-235b':
                raise ValueError('Expected unique pairings with the Qwen3-VL-235B backend')
            pairing[key] = (row['run_id'], '')
    if set(pairing) != expected:
        raise ValueError('Expected one execution for each task and agent (150 traces)')
    return composition.composite_runs(definitions, index, 5, pairing=pairing, external=True)


def load_continuous(path, k):
    runs = []
    for (app, controller), tasks in composition.interaction_index(path).items():
        if app != 'element' or controller not in AGENTS:
            raise ValueError('Expected Element traces from the three agent classes')
        for task, sources in tasks.items():
            for source in sources:
                if len(source['interactions']) < k:
                    raise ValueError('Continuous execution has fewer than the required interactions')
                runs.append(dict(app=app, controller=controller, composite_task_id=task,
                                 source_run_ids=[source['run_id']], interactions=source['interactions']))
    if Counter(row['controller'] for row in runs) != dict.fromkeys(AGENTS, 5):
        raise ValueError('Expected five continuous executions per agent')
    if len({row['source_run_ids'][0] for row in runs}) != 15:
        raise ValueError('Expected 15 distinct continuous executions')
    return runs


def evaluate(samples, models, sizes, mode, amount, rng):
    vectors = defaultdict(list)
    for sample in samples:
        app = sample['app']
        k = sizes[app]
        rows = sample['interactions']
        if mode == 'fixed':
            rows = retime(rows, fixed=amount)
        elif mode == 'random':
            rows = retime(rows, amplitude=amount, rng=rng)
        run = '|'.join(sample['source_run_ids'])
        features = window.row_for_window(app, run, sample['composite_task_id'], rows[:k], k)
        vectors[app].append((sample, [features[col] for col in COLS]))
    predictions = []
    for app, entries in vectors.items():
        labels = models[app].predict(np.asarray([features for _, features in entries]))
        for (sample, _), predicted in zip(entries, labels):
            predictions.append(dict(app=app, k=sizes[app], task=sample['composite_task_id'],
                                    source_run_ids=json.dumps(sample['source_run_ids']),
                                    actual=sample['controller'], predicted=predicted))
    return pd.DataFrame(predictions)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--experiment', choices=('fixed', 'random', 'continuous'), required=True)
    parser.add_argument('--interactions', required=True, type=Path)
    parser.add_argument('--run-pairing', type=Path)
    parser.add_argument('--models', required=True, type=Path)
    parser.add_argument('--out', required=True, type=Path)
    args = parser.parse_args()
    if args.experiment == 'continuous':
        sizes = {'element': SELECTED['element']}
        samples = load_continuous(args.interactions, sizes['element'])
    else:
        if not args.run_pairing:
            parser.error('--run-pairing is required for fixed and random timing')
        sizes = SELECTED
        samples = load_composites(args)
    models, training_sources = {}, set()
    for app, k in sizes.items():
        bundle = joblib.load(args.models / f'{app}-k{k}.joblib')
        if (bundle['app'] != app or bundle['k'] != k or bundle['feature_columns'] != COLS
                or set(bundle['model'].classes_) != set(LABELS)):
            raise ValueError(f'Unexpected classifier for {app} k={k}')
        if not bundle.get('training_source_hashes'):
            raise ValueError(f'Missing training source digests for {app}')
        training_sources.update(bundle['training_source_hashes'])
        models[app] = bundle['model']
    if any(digest(source) in training_sources for sample in samples for source in sample['source_run_ids']):
        raise ValueError('Test and training source traces overlap')
    if args.experiment == 'fixed':
        conditions = [('baseline', 0, None)] + [('fixed', gap, None) for gap in (0, 100, 250, 500, 1000)]
    elif args.experiment == 'random':
        conditions = [('baseline', 0, None)] + [
            ('random', bound, seed) for bound in (25, 100, 500, 1000, 5000) for seed in range(30)]
    else:
        conditions = [('continuous', 0, None)]
    predictions, scores = [], []
    for mode, amount, seed in conditions:
        rows = evaluate(samples, models, sizes, mode, amount, np.random.default_rng(seed))
        metadata = dict(condition=mode, milliseconds=amount, seed=seed)
        predictions.append(rows.assign(**metadata))
        scores.append(dict(**metadata, traces=len(rows), **metrics(rows.actual, rows.predicted, AGENTS)))
    args.out.mkdir(parents=True, exist_ok=True)
    pd.concat(predictions, ignore_index=True).to_csv(args.out / 'predictions.csv', index=False)
    scores = pd.DataFrame(scores)
    scores.to_csv(args.out / 'repetitions.csv', index=False)
    summary = scores.groupby(['condition', 'milliseconds']).agg(
        repetitions=('macro_f1', 'size'), macro_f1=('macro_f1', 'mean'), accuracy=('accuracy', 'mean'))
    summary.to_csv(args.out / 'summary.csv')
    if args.experiment == 'continuous':
        counts = confusion_matrix(rows.actual, rows.predicted, labels=LABELS)[1:]
        pd.DataFrame(counts, index=AGENTS, columns=LABELS).to_csv(args.out / 'confusion.csv')
        precision, recall, f1, support = precision_recall_fscore_support(
            rows.actual, rows.predicted, labels=AGENTS, average=None, zero_division=0)
        pd.DataFrame(dict(agent=AGENTS, precision=precision, recall=recall, f1=f1,
                          support=support)).to_csv(args.out / 'per-class.csv', index=False)
    print(summary.to_string())


if __name__ == '__main__':
    main()
