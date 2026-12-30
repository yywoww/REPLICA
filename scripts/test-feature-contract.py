"""Regression checks for source boundaries and the classifier feature contract."""
import importlib.util
import json
from pathlib import Path
import unittest

ROOT=Path(__file__).resolve().parents[1]
def load(name,path):
    s=importlib.util.spec_from_file_location(name,path);m=importlib.util.module_from_spec(s);s.loader.exec_module(m);return m
C=load('composite',ROOT/'analysis/build-composite-window-features.py')
W=C.WINDOW
E=load('exposure',ROOT/'analysis/analyze-action-feature-exposure.py')
def interaction(run,start,x=0):
    return dict(runId=run,controller='hermes',action='message.send',inputs=[dict(layer='input',kind='pointermove',at=start,pointer=dict(x=x,y=0),windowBounds=dict(width=100,height=100))],actionEvent=dict(layer='action',at=start+10,detail={'actionId':'message.send'}))
class Contract(unittest.TestCase):
    def test_mean_interval_inserted(self):
        r=C.rebase_interactions([interaction('a',100),interaction('a',200),interaction('b',1000)])
        self.assertEqual([x['inputs'][0]['at'] for x in r],[0,100,210])
        f=W.row_for_window('element','combined','task',r,3)
        self.assertAlmostEqual(f['time_event_interval_mean_ratio'],0.2)
        self.assertAlmostEqual(f['time_event_interval_max_ratio'], 100 / 220)
    def test_spatial_boundary_excluded(self):
        r=C.rebase_interactions([interaction('a',100,0),interaction('b',100,100)])
        f=W.row_for_window('element','combined','task',r,2)
        self.assertEqual(f['space_pointer_path_ratio'],0)
        self.assertEqual(f['space_pointer_displacement_ratio'],0)
        self.assertEqual(f['seq_repeated_action_type_ratio'],1)
    def test_feature_schema(self):
        r=[interaction('a',100),interaction('a',200)]
        f=W.row_for_window('element','combined','task',r,2)
        expected=json.loads((ROOT/'config/feature-columns.json').read_text())
        actual=[key for key in f if key.startswith(('op_','time_','space_','seq_','recovery_'))]
        self.assertEqual(actual,expected)
        self.assertEqual(len(actual),137)
    def test_mapping(self):
        rows=C.read_definitions(ROOT/'tasks/composite_tasks/source-task-mapping.csv')
        self.assertEqual(len(rows),50)
        for r in rows:
            tasks=json.loads((ROOT/'tasks/atomic_operations'/f"{r['app']}.json").read_text())['tasks']
            self.assertTrue(set(r['source_tasks'])<={t['id'] for t in tasks})
    def test_explicit_round_pairing(self):
        index, pairs = {}, {}
        definitions = [dict(app='element', composite_task_id='EC01', source_tasks=['E01'])]
        for actor in C.CONTROLLERS:
            sources = []
            for round_id in range(1, 11):
                run = f"{actor}-{round_id}"
                sources.append({'run_id': run, 'interactions': [interaction(run, 100)]})
                pairs['element', actor, 'EC01', 'E01', round_id] = (run, str(round_id))
            index['element', actor] = {'E01': sources}
        result = C.composite_runs(definitions, index, 1, pairing=pairs)
        self.assertEqual(len(result), 40)
        self.assertEqual(result[0]['source_run_ids'], [f'{C.CONTROLLERS[0]}-1'])
        pairs['element', 'codex', 'EC01', 'E01', 2] = ('codex-1', '2')
        with self.assertRaisesRegex(ValueError, 'already assigned'):
            C.composite_runs(definitions, index, 1, pairing=pairs)

    def test_zero_span_bridge(self):
        first = interaction('a', 100)
        first['actionEvent']['at'] = 100
        rows = C.rebase_interactions([first, interaction('b', 200)])
        self.assertEqual(rows[1]['inputs'][0]['at'], 0)

    def test_temporal_bursts_and_recovery_wait(self):
        def window(times, correction=False):
            events = [dict(layer='input', kind='input', at=t,
                           text={'inputType': 'deleteContentBackward' if correction and i == 0 else 'insertText'})
                      for i, t in enumerate(times)]
            return W.row_for_window('element', 'test', 'task', [dict(
                controller='human', action='message.send', inputs=events,
                actionEvent=dict(layer='action', at=100))], 1)
        clustered = window([0, 1, 2, 90])
        dispersed = window([0, 30, 60, 90])
        self.assertEqual(clustered['seq_input_burstiness'], .75)
        self.assertEqual(dispersed['seq_input_burstiness'], .25)
        self.assertEqual(dispersed['recovery_waiting_ratio'], .9)
        self.assertEqual(window([0, 1, 2, 90])['recovery_waiting_ratio'], .88)
        self.assertEqual(window([0, 30, 60, 90], True)['recovery_waiting_ratio'], .9)
        self.assertEqual(window([0])['seq_input_burstiness'], 0)

    def test_action_delay_does_not_borrow_inputs_from_preceding_interaction(self):
        first = interaction('a', 0)
        second = interaction('a', 10)
        second['inputs'] = []
        result = W.row_for_window('element', 'a', 'EC01', [first, second], 2)
        self.assertEqual(result['time_input_to_action_delay_mean_ratio'], .5)
        self.assertEqual(result['time_input_to_action_delay_max_ratio'], .5)

    def test_recovery_wait_stays_within_the_interaction(self):
        rows = [interaction('a', 0), interaction('a', 65)]
        features = W.row_for_window('element', 'a', 'EC01', rows, 2)
        self.assertAlmostEqual(features['time_pause_ratio'], 55 / 75)
        self.assertEqual(features['recovery_waiting_ratio'], 0)

    def test_exposure_uses_observed_fields_including_valid_zero(self):
        row = interaction('a', 0)
        row['inputs'] = [
            dict(layer='input', kind='wheel', at=0, wheel=dict(deltaY=0),
                 windowBounds=dict(width=100, height=100)),
        ]
        flags, evidence = E.exposure(row)
        self.assertEqual(flags, dict(operation=True, time=True, space=True,
                                     sequence=False, recovery=True))
        self.assertEqual(evidence['num_pointer_samples'], 0)
        row['inputs'].append(dict(layer='input', kind='unknown', at=2))
        flags, _ = E.exposure(row)
        self.assertTrue(flags['operation'])
        self.assertFalse(flags['sequence'])
        row['inputs'].append(dict(layer='input', kind='keydown', at=3))
        flags, _ = E.exposure(row)
        self.assertTrue(flags['operation'])
        self.assertFalse(flags['sequence'])
        row['inputs'].append(dict(layer='input', kind='keyup', at=4))
        flags, evidence = E.exposure(row)
        self.assertTrue(flags['sequence'])
        self.assertIn('seq_transition_key_down_to_key_up', evidence['valid_features'])
        row['inputs'] = []
        flags, _ = E.exposure(row)
        self.assertFalse(any(flags.values()))

    def test_one_edit_can_expose_an_input_to_action_transition(self):
        row = interaction('a', 0)
        row['inputs'] = [dict(layer='input', kind='input', at=0,
                              text={'inputType': 'insertText'})]
        features = W.row_for_window('element', 'a', 'EC01', [row], 1)
        self.assertEqual(features['seq_transition_edit_to_action'], 1)
        flags, evidence = E.exposure(row)
        self.assertTrue(flags['sequence'])
        valid = evidence['valid_features']
        self.assertIn('seq_transition_edit_to_action', valid)
        self.assertIn('recovery_deletion_ratio', valid)
        self.assertEqual(features['recovery_deletion_ratio'], 0)
        self.assertNotIn('seq_transition_entropy', valid)
        self.assertNotIn('seq_action_transition_entropy', valid)

    def test_observed_nonadjacent_transition_can_have_zero_ratio(self):
        row = interaction('a', 0)
        row['inputs'] = [dict(layer='input', kind=kind, at=at)
                         for at, kind in enumerate(('keydown', 'focus', 'keyup'))]
        features = W.row_for_window('element', 'a', 'EC01', [row], 1)
        _, evidence = E.exposure(row)
        self.assertEqual(features['seq_transition_key_down_to_key_up'], 0)
        self.assertIn('seq_transition_key_down_to_key_up', evidence['valid_features'])

    def test_generic_target_category_does_not_require_an_identifier(self):
        row = interaction('a', 0)
        row['inputs'][0]['target'] = {'controlKind': 'button'}
        features = W.row_for_window('element', 'a', 'EC01', [row], 1)
        self.assertEqual(features['space_target_type_ratio_button'], 1)
        self.assertEqual(features['recovery_repeated_target_ratio'], 0)

    def test_pairing_required(self):
        with self.assertRaises(ValueError):C.composite_runs([],{},1)
if __name__=='__main__':unittest.main()
