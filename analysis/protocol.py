
import json
import numpy as np
import pandas as pd
from sklearn.ensemble import ExtraTreesClassifier
from sklearn.metrics import f1_score, accuracy_score
from split_policy import assign_folds, splits, SEED
from validate_executions import LABELS, validate, ROOT

COLS = json.loads((ROOT / 'config/feature-columns.json').read_text())
GROUPS = ('op', 'time', 'space', 'seq', 'recovery')


def read_table(path):
    df = pd.read_csv(path, dtype={'participant_id': str, 'composite_run_id': str},
                     keep_default_na=False)
    if set(COLS) - set(df):
        raise ValueError('Input must include all configured features')
    df[COLS] = df[COLS].astype(float)
    if not np.isfinite(df[COLS].to_numpy()).all():
        raise ValueError('Nonfinite feature value')
    if 'participant_id' in df:
        df['participant_id'] = df.participant_id.str.strip()
    return df


def load(path, out):
    df = read_table(path)
    if 'decision_model' not in df:
        raise ValueError('Missing recorded decision_model for evaluation')
    validate(df)
    df = assign_folds(df)
    out.mkdir(parents=True, exist_ok=True)
    df.loc[df.window_k == 1, ['app', 'composite_task_id', 'composite_run_id',
                             'controller', 'fold']].to_csv(out/'folds.csv', index=False)
    return df


def source_sets():
    # Keep only columns with a single event source, including their denominators.
    # Window duration, mixed transition totals and event totals include both sources.
    # Viewport-normalized spatial fields can read bounds from Action events.
    input_fields = {'space_path_efficiency', 'space_trajectory_length_ratio',
                    'space_curvature_mean', 'space_curvature_std', 'space_target_switch_ratio',
                    'recovery_deletion_ratio', 'recovery_paste_ratio', 'recovery_repeated_target_ratio'}
    inputs = [c for c in COLS if (c.startswith(('op_input_ratio_', 'space_target_type_ratio_'))
              and c != 'op_input_ratio_action') or c in input_fields]
    actions = [c for c in COLS if c.startswith('op_action_type_ratio_') or c in {
        'op_action_entropy', 'op_unique_action_ratio', 'time_action_interval_cv',
        'seq_action_transition_entropy', 'seq_repeated_action_type_ratio'}]
    return {'input_only': inputs, 'action_only': actions}


def baselines():
    mouse = {
        'op_input_ratio_pointer_move', 'op_input_ratio_pointer_down',
        'op_input_ratio_pointer_up', 'op_input_ratio_click', 'op_input_ratio_wheel',
        'op_input_ratio_scroll', 'space_pointer_path_ratio',
        'space_pointer_displacement_ratio', 'space_path_efficiency',
        'space_trajectory_length_ratio', 'space_speed_mean', 'space_speed_std',
        'space_speed_max', 'space_curvature_mean', 'space_curvature_std',
        'space_scroll_magnitude_ratio', 'seq_transition_pointer_move_to_pointer_down',
        'seq_transition_pointer_down_to_pointer_up', 'seq_transition_pointer_up_to_click',
    }
    keyboard = {'op_input_ratio_key_down', 'op_input_ratio_key_up',
                'seq_transition_key_down_to_key_up'}
    return {'timing': [c for c in COLS if c.startswith('time_')],
            'mouse': [c for c in COLS if c in mouse],
            'keyboard': [c for c in COLS if c in keyboard]}


def model(trees=300):
    return ExtraTreesClassifier(n_estimators=trees, random_state=SEED,
                                class_weight='balanced', n_jobs=1)


def metrics(actual, predicted, labels=LABELS):
    return dict(macro_f1=f1_score(actual, predicted, average='macro', labels=labels,
                                  zero_division=0), accuracy=accuracy_score(actual, predicted))


def select_k(scores):
    return min((k for k, score in scores.items() if score >= .90), default=None)


def cv(frame, fields, trees=300, binary=False, estimator=None):
    records, scores = [], []
    if binary:
        frame = frame.assign(controller=np.where(frame.controller == 'human','human','agent'))
    for fold, train, test in splits(frame):
        clf = model(trees) if estimator is None else estimator
        clf.fit(train[fields], train.controller)
        pred = clf.predict(test[fields])
        score = metrics(test.controller, pred, ['human','agent'] if binary else LABELS)
        if binary:
            score['agent_f1'] = f1_score(test.controller, pred, pos_label='agent', zero_division=0)
        scores.append(score)
        for r, guess in zip(test.itertuples(), pred):
            records.append(dict(app=r.app, k=int(r.window_k), fold=fold, task=r.composite_task_id,
                                run=r.composite_run_id, actual=r.controller, predicted=guess))
    return pd.DataFrame(scores), pd.DataFrame(records)
