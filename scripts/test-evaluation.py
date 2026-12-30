"""Regression tests for feature sources, nested validation and execution isolation."""
import importlib.util
import json
from pathlib import Path
import sys
import unittest
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'analysis'))
from protocol import COLS, baselines, select_k, source_sets
from split_policy import assign_folds
from validate_executions import LABELS, TASKS, digest, validate


def script(name):
    spec = importlib.util.spec_from_file_location(name, ROOT/'evaluation'/f'{name}.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Evaluation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        samples = []
        for (app, task), atoms in TASKS.items():
            if app != 'element':
                continue
            for c in LABELS:
                for n in range(10):
                    run = f'{task}-{c}-{n}'
                    for k in range(1,6):
                        samples.append(dict(app=app, controller=c, window_k=k, composite_run_id=run,
                            composite_task_id=task, source_run_ids=json.dumps([run+s for s in atoms]),
                            participant_id=f'p{n}' if c == 'human' else ''))
        cls.frame = pd.DataFrame(samples)

    def test_folds(self):
        validate(self.frame)
        result = assign_folds(self.frame.sample(frac=1, random_state=1))
        self.assertTrue(result.groupby('composite_run_id').fold.nunique().eq(1).all())
        self.assertTrue(result[result.controller=='human'].groupby('participant_id').fold.nunique().eq(1).all())
        pd.testing.assert_frame_equal(result, assign_folds(self.frame))

    def test_reject_inconsistent_sources(self):
        d = self.frame.copy()
        d.loc[5,'source_run_ids'] = d.loc[0,'source_run_ids']
        with self.assertRaises(ValueError):
            validate(d)
        d = self.frame.copy()
        d.loc[1,'participant_id'] = 'changed'
        with self.assertRaises(ValueError):
            validate(d)

    def test_holdout(self):
        held = self.frame[self.frame.composite_task_id=='EC01']
        train = self.frame[self.frame.composite_task_id!='EC01']
        remaining = script('nested-loto').exclude_people(train,held)
        self.assertFalse(remaining.controller.eq('human').any())
        self.assertEqual(select_k({1:.88,2:.9,3:.99}), 2)
        self.assertIsNone(select_k({1:.89,5:.89}))

    def test_representations(self):
        fields = source_sets()
        a,b = map(set, fields.values())
        self.assertFalse(a & b)
        self.assertFalse((a|b) & {'op_input_per_action','time_input_to_action_delay_mean_ratio',
                        'op_event_entropy','seq_transition_edit_to_action','space_speed_max'})
        self.assertFalse(a & {'seq_input_burstiness', 'space_pointer_path_ratio',
                              'space_pointer_displacement_ratio', 'space_scroll_magnitude_ratio'})
        self.assertTrue({c for c in COLS if c.startswith('op_action_type_ratio_')} <= b)
        self.assertTrue(all(v and set(v) <= set(COLS) for v in baselines().values()))
        self.assertFalse(set(baselines()['mouse'] + baselines()['keyboard']) & {
            'op_action_type_ratio_message.scroll_history', 'op_action_type_ratio_discount.edit',
            'seq_transition_pointer_up_to_action', 'seq_transition_edit_to_action'})

    def test_external(self):
        check = script('cross-configuration').check_external
        rows = []
        for (app, task), atoms in TASKS.items():
            for agent in LABELS[1:]:
                run = task+agent
                rows.append(dict(app=app, composite_task_id=task, composite_run_id=run,
                                 controller=agent, decision_model='Qwen3.8-Flash', window_k=5,
                                 observed_actions=5, source_run_ids=json.dumps([run+x for x in atoms])))
        table = pd.DataFrame(rows)
        check(table, set())
        with self.assertRaises(ValueError):
            check(table, {digest(json.loads(rows[0]['source_run_ids'])[0])})
        with self.assertRaises(ValueError):
            check(table.iloc[:-1], set())


if __name__ == '__main__':
    unittest.main()
