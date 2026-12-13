"""Check execution identity, task balance and the five nested prefixes."""
import csv
import hashlib
import json
from pathlib import Path

LABELS = ('human', 'codex', 'hermes', 'openclaw')
ROOT = Path(__file__).resolve().parents[1]
with (ROOT / 'tasks/composite_tasks/source-task-mapping.csv').open() as handle:
    TASKS = {(r['app'], r['composite_task_id']): json.loads(r['source_tasks'])
             for r in csv.DictReader(handle)}
APPS = {a for a, t in TASKS}


def digest(source):
    return hashlib.sha256(source.encode()).hexdigest()


def source_ids(row):
    ids = json.loads(row.source_run_ids)
    tasks = TASKS[(row.app, row.composite_task_id)]
    if not isinstance(ids, list) or len(ids) != len(tasks) or any(
            not isinstance(x, str) or not x.strip() for x in ids):
        raise ValueError('Expected one source run ID per atomic operation')
    if hasattr(row, 'source_tasks') and json.loads(row.source_tasks) != tasks:
        raise ValueError('Unexpected atomic task order')
    return tuple(x.strip() for x in ids)


def validate(frame):
    required = {'app', 'controller', 'composite_task_id', 'composite_run_id',
                'participant_id', 'window_k', 'source_run_ids'}
    if frame.empty or required - set(frame):
        raise ValueError(f'Complete execution metadata required: {sorted(required - set(frame))}')
    for field in required - {'participant_id'}:
        if frame[field].fillna('').astype(str).str.strip().eq('').any():
            raise ValueError(f'Missing {field}')
    if 'observed_actions' in frame and not frame.observed_actions.eq(frame.window_k).all():
        raise ValueError('Incomplete prefix')
    if 'available_interactions' in frame and not frame.available_interactions.ge(5).all():
        raise ValueError('All executions must contain at least five interactions')
    if not set(frame.app) <= APPS:
        raise ValueError('Unknown application')
    if 'decision_model' in frame:
        backends = frame.loc[frame.controller != 'human', 'decision_model'].str.strip().str.lower()
        if not backends.isin(['qwen3-vl-235b','qwen3-vl-235B']).all():
            raise ValueError('Unexpected baseline decision model')
    used = set()
    for app, rows in frame.groupby('app'):
        tasks = {t for a, t in TASKS if a == app}
        if set(rows.window_k) != set(range(1, 6)):
            raise ValueError(f'{app}: expected k=1 through 5')
        reference = None
        for k, cohort in rows.groupby('window_k'):
            counts = cohort.groupby(['composite_task_id', 'controller']).size()
            if (set(counts.index) != {(t, c) for t in tasks for c in LABELS}
                    or not counts.eq(10).all() or not cohort.composite_run_id.is_unique):
                raise ValueError(f'{app} k={k}: expected ten executions per task and operator')
            human = cohort[cohort.controller.eq('human')]
            if (human.participant_id.fillna('').astype(str).str.strip().eq('').any()
                    or human.duplicated(['composite_task_id', 'participant_id']).any()):
                raise ValueError('Ten distinct participant IDs required per task')
            cohort_ids = {}
            for r in cohort.itertuples():
                ids = source_ids(r)
                if k == 1:
                    if len(set(ids)) != len(ids) or used.intersection(ids):
                        raise ValueError('Source run assigned to multiple executions')
                    used.update(ids)
                cohort_ids[r.composite_run_id] = (r.composite_task_id, r.controller, ids,
                                                 str(r.participant_id), getattr(r, 'available_interactions', None))
            if reference is not None and reference != cohort_ids:
                raise ValueError(f'{app}: execution identity changed between prefixes')
            reference = cohort_ids
    if set(frame.app) == APPS:
        people = frame[(frame.controller == 'human') & (frame.window_k == 1)]
        counts = people.groupby('participant_id').size()
        if len(counts) != 100 or not counts.eq(5).all():
            raise ValueError('Expected 100 participants completing five distinct tasks each')
