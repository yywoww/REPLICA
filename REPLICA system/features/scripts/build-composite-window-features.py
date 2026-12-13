#!/usr/bin/env python3
"""Offline composite construction with explicit source boundaries."""

import argparse
import copy
import csv
import importlib.util
import json
from collections import defaultdict
from itertools import groupby
from pathlib import Path


CONTROLLERS = ("codex", "hermes", "human", "openclaw")
HERE = Path(__file__).resolve().parent


def load_window_module():
    path = HERE / "build-window-features.py"
    spec = importlib.util.spec_from_file_location("replica_window_features", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


WINDOW = load_window_module()


def parse_args():
    parser = argparse.ArgumentParser()
    parser.add_argument("--interactions", required=True)
    parser.add_argument("--definitions", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--max-prefix", type=int, default=5)
    parser.add_argument("--pool-independent-runs", action="store_true")
    parser.add_argument("--strict-four-label-only", action="store_true")
    parser.add_argument('--run-pairing',required=True,help='CSV: app, controller, composite_task_id, task_id, round, run_id, participant_id, decision_model')
    parser.add_argument('--external', action='store_true',
                        help='One round per agent with recorded Qwen3.8-Flash decision_model')
    return parser.parse_args()


def read_definitions(path):
    if Path(path).suffix.lower() == '.json':
        raise ValueError('Composite prompt JSON is descriptive. Supply a CSV with app, composite_task_id and source_tasks (JSON array of atomic task IDs). Do not infer mappings from prompts.')
    with open(path, newline="") as handle:
        rows = list(csv.DictReader(handle))
    for row in rows:
        if not {'app','composite_task_id','source_tasks'}.issubset(row):
            raise ValueError('Definitions CSV requires app, composite_task_id, source_tasks')
        row["source_tasks"] = json.loads(row["source_tasks"])
    return rows


def interaction_index(path):
    grouped = defaultdict(lambda: defaultdict(lambda: defaultdict(list)))
    with open(path) as handle:
        for line in handle:
            if not line.strip():
                continue
            row = json.loads(line)
            key = (str(row.get("app")), str(row.get("controller")))
            grouped[key][str(row.get("taskId"))][str(row.get("runId"))].append(row)

    output = defaultdict(lambda: defaultdict(dict))
    for key, tasks in grouped.items():
        for task, runs in tasks.items():
            output[key][task] = []
            for run_id in sorted(runs):
                interactions = sorted(runs[run_id], key=lambda row: WINDOW.numeric_time(row.get('actionEvent') or {}))
                output[key][task].append({"run_id": run_id, "interactions": interactions})
    return output


def rebase_interactions(interactions):
    """Preserve source timing and insert one interval at each source join."""
    output = []
    cursor = 0.0
    for source_run, group in groupby(interactions, key=lambda row: row["runId"]):
        rows = copy.deepcopy(list(group))
        events = [row.get("inputs", []) + [row["actionEvent"]] for row in rows]
        times = [[WINDOW.numeric_time(event) for event in items] for items in events]
        origin = min(min(values) for values in times)
        end = max(max(values) for values in times)
        for items, values in zip(events, times):
            for event, timestamp in zip(items, values):
                event["at"] = cursor + (timestamp - origin)
                event["_source_segment"] = source_run
        output.extend(rows)
        # Mean consecutive Action interval over the entire preceding atomic trace.
        action_times = sorted(WINDOW.numeric_time(row["actionEvent"]) for row in rows)
        bridge = WINDOW.mean([b - a for a, b in zip(action_times, action_times[1:])])
        cursor += (end - origin) + bridge
    return output


def composite_runs(definitions, index, minimum, pool_independent_runs=False, pairing=None, external=False):
    if pool_independent_runs:
        raise ValueError('Pooling independent rounds is disabled; provide explicit run pairing')
    if pairing is None:raise ValueError('Explicit round-to-run pairing is required')
    samples = []
    used_sources = set()
    for definition in definitions:
        app = definition["app"]
        composite = definition["composite_task_id"]
        tasks = definition["source_tasks"]
        participants = set()
        for controller in CONTROLLERS:
            if external and controller == "human":
                continue
            prefix = (app, controller, composite)
            for round_id in range(1, 2 if external else 11):
                interactions, source_ids, participant_ids = [], [], set()
                for task in tasks:
                    key = (*prefix, task, round_id)
                    if key not in pairing:
                        raise ValueError(f"Missing independent execution: {key}")
                    run_id, participant = pairing[key]
                    if run_id in used_sources:
                        raise ValueError(f"Source run already assigned: {run_id}")
                    candidates = [r for r in index.get((app, controller), {}).get(task, [])
                                  if r["run_id"] == run_id]
                    if len(candidates) != 1:
                        raise ValueError(f"Paired run is missing or ambiguous: {run_id}")
                    used_sources.add(run_id)
                    source_ids.append(run_id)
                    participant_ids.add(participant)
                    interactions.extend(candidates[0]["interactions"])
                if len(interactions) < minimum:
                    raise ValueError(f"{prefix} round {round_id}: insufficient interactions")
                participant = ""
                if controller == "human":
                    if len(participant_ids) != 1 or "" in participant_ids:
                        raise ValueError(f"{prefix} round {round_id}: one participant ID required")
                    participant = participant_ids.pop()
                    if participant in participants:
                        raise ValueError(f"{composite}: ten distinct human participants required")
                    participants.add(participant)
                samples.append(dict(app=app, controller=controller, composite_task_id=composite,
                                    run_index=round_id, source_tasks=tasks, source_run_ids=source_ids,
                                    participant_id=participant, interactions=rebase_interactions(interactions)))
    return samples


def build_rows(samples, max_prefix):
    labels_by_run = defaultdict(set)
    for sample in samples:
        key = (sample["app"], sample["composite_task_id"], sample["run_index"])
        labels_by_run[key].add(sample["controller"])

    rows = []
    for sample in samples:
        key = (sample["app"], sample["composite_task_id"], sample["run_index"])
        strict = labels_by_run[key] == set(CONTROLLERS)
        composite_run_id = (
            f"{sample['composite_task_id']}:{sample['controller']}:r{sample['run_index']}"
        )
        for prefix in range(1, max_prefix + 1):
            selected = sample["interactions"][:prefix]
            row = WINDOW.row_for_window(
                sample["app"], composite_run_id, sample["composite_task_id"], selected, prefix
            )
            row.update({
                "composite_task_id": sample["composite_task_id"],
                "composite_run_id": composite_run_id,
                "run_index": sample["run_index"],
                "participant_id": sample["participant_id"],
                "source_tasks": json.dumps(sample["source_tasks"]),
                "source_run_ids": json.dumps(sample["source_run_ids"]),
                "available_interactions": len(sample["interactions"]),
                "prefix_k": prefix,
                "strict_four_label_qualified": strict,
            })
            rows.append(row)
    return rows


def write_csv(path, rows):
    fields = list(rows[0]) if rows else ["empty"]
    with open(path, "w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def main():
    args = parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    definitions = read_definitions(args.definitions)
    if args.external and (args.max_prefix != 5 or args.strict_four_label_only):
        raise ValueError('External evaluation uses three agents and k=5')
    pairing={}
    with open(args.run_pairing,newline='') as handle:
        for row in csv.DictReader(handle):
            key=(row['app'],row['controller'],row['composite_task_id'],row['task_id'],int(row['round']))
            if key in pairing:raise ValueError(f'Duplicate run pairing: {key}')
            backend = row.get('decision_model','').strip().lower()
            if args.external:
                if backend != 'qwen3.8-flash' or row['controller'] == 'human' or key[-1] != 1:
                    raise ValueError('External runs require one Qwen3.8-Flash round per agent')
            elif row['controller'] != 'human' and backend not in (
                    'qwen3-vl-235b', 'qwen3-vl-235B'):
                raise ValueError('Expected a recorded Qwen3-VL-235B backend for every agent source')
            pairing[key]=(row['run_id'], row.get('participant_id', '').strip())
    samples = composite_runs(
        definitions,
        interaction_index(args.interactions),
        args.max_prefix,
        pool_independent_runs=args.pool_independent_runs,
        pairing=pairing, external=args.external,
    )
    all_samples = samples
    labels_by_composite = defaultdict(set)
    for sample in samples:
        labels_by_composite[(sample["app"], sample["composite_task_id"])].add(
            sample["controller"]
        )
    qualified_composites = {
        key for key, labels in labels_by_composite.items()
        if labels == set(CONTROLLERS)
    }
    if args.strict_four_label_only:
        samples = [
            sample for sample in samples
            if (sample["app"], sample["composite_task_id"]) in qualified_composites
        ]
    rows = build_rows(samples, args.max_prefix)
    if args.external:
        rows = [row for row in rows if row['window_k'] == 5]
        for row in rows:
            row['decision_model'] = 'Qwen3.8-Flash'
    else:
        for row in rows:
            row['decision_model'] = 'Qwen3-VL-235B' if row['controller'] != 'human' else ''
    write_csv(out / "composite-window-features.csv", rows)

    categories = {
        "operation_composition": [name for name in rows[0] if name.startswith("op_")],
        "temporal_rhythm": [name for name in rows[0] if name.startswith("time_")],
        "spatial_interaction": [name for name in rows[0] if name.startswith("space_")],
        "interaction_sequence": [name for name in rows[0] if name.startswith("seq_")],
        "recovery_behavior": [name for name in rows[0] if name.startswith("recovery_")],
    } if rows else {}
    strict_keys = {
        (row["app"], row["composite_task_id"], row["run_index"])
        for row in rows if row["strict_four_label_qualified"]
    }
    report = {
        "schema_version": "replica-composite-window-features-v1",
        "paper_feature_categories": {name: len(fields) for name, fields in categories.items()},
        "feature_fields": categories,
        "normalization": {
            "composition_sequence_recovery": "input/action ratios; entropy and efficiency bounded to [0,1] where applicable",
            "temporal": "intervals and delays relative to window duration; coefficient of variation is dimensionless",
            "spatial": "distance relative to viewport diagonal; speed relative to window duration; curvature relative to pi",
            "classifier_scaling": "training-fold StandardScaler for LR, Linear SVM and kNN only",
        },
        "max_prefix_k": args.max_prefix,
        "source_composite_runs": len(samples),
        "source_composite_runs_before_strict_filter": len(all_samples),
        "feature_rows": len(rows),
        "strict_four_label_composite_runs": len(strict_keys),
        "strict_four_label_composite_tasks": len(qualified_composites),
        "run_pooling": (
            "independent input run pools; upstream extraction controls result and quality inclusion; replicate indexes need not match"
            if args.pool_independent_runs else
            "corresponding run indexes"
        ),
        "strict_four_label_only": args.strict_four_label_only,
        "execution_policy": "use independently collected real runs only; no synthetic perturbation or replication",
    }
    (out / "feature-report.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
