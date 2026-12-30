"""Assign each participant and each agent execution once, before any model fit."""
import numpy as np

SEED = 20260823
FOLDS = 5


def assign_folds(frame, seed=SEED):
    # Inputs have passed validate(). Each atomic source belongs to a single execution.
    units = frame[frame.window_k == 1].sort_values(['app', 'composite_run_id']).copy()
    rng = np.random.default_rng(seed)
    units['fold'] = -1
    humans = units[units.controller == 'human']
    # A participant can contribute to several applications. Balance their task counts
    # globally, breaking ties by application load and then total fold size.
    task_load = {t: np.zeros(FOLDS, int) for t in units.composite_task_id.unique()}
    app_load = {a: np.zeros(FOLDS, int) for a in units.app.unique()}
    load = np.zeros(FOLDS, int)
    people = list(humans.groupby('participant_id'))
    rng.shuffle(people)
    for _, block in sorted(people, key=lambda pair: -len(pair[1])):
        tasks, apps = block.composite_task_id.tolist(), block.app.tolist()
        order = rng.permutation(FOLDS)
        fold = min(order, key=lambda i: (sum(task_load[t][i] for t in tasks),
                                         sum(app_load[a][i] for a in apps), load[i]))
        units.loc[block.index, 'fold'] = fold
        for task, app in zip(tasks, apps):
            task_load[task][fold] += 1
            app_load[app][fold] += 1
            load[fold] += 1
    agents = units[units.controller != 'human']
    for _, block in agents.groupby(['app', 'controller', 'composite_task_id']):
        units.loc[rng.permutation(block.index), 'fold'] = np.arange(len(block)) % FOLDS
    if (units.fold < 0).any() or not units.groupby(['app','controller']).fold.nunique().eq(FOLDS).all():
        raise ValueError('Insufficient participant-disjoint groups for five folds')
    keys = ['app', 'composite_run_id']
    return frame.drop(columns='fold', errors='ignore').merge(
        units[keys + ['fold']], on=keys, validate='many_to_one').sort_values(
        ['app', 'window_k', 'composite_run_id']).reset_index(drop=True)


def splits(frame):
    for fold in range(FOLDS):
        train, test = frame[frame.fold != fold], frame[frame.fold == fold]
        if set(train.controller) != set(frame.controller) or set(test.controller) != set(frame.controller):
            raise ValueError('Missing class in grouped fold')
        yield fold, train, test
