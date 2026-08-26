#!/usr/bin/env python3
"""Build paper-aligned five-category features for composite task windows."""

import argparse
import copy
import csv
import importlib.util
import json
from collections import defaultdict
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
    return parser.parse_args()


def read_definitions(path):
    with open(path, newline="") as handle:
        rows = list(csv.DictReader(handle))
    for row in rows:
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
                interactions = sorted(
                    runs[run_id],
                    key=lambda row: (
                        float(row.get("source", {}).get("actionSeq", 0)),
                        str(row.get("interactionId", "")),
                    ),
                )
                output[key][task].append({"run_id": run_id, "interactions": interactions})
    return output


def rebase_interactions(interactions):
    """Preserve within-interaction timing while removing artificial task gaps."""
    output = []
    cursor = 0.0
    for original in interactions:
        row = copy.deepcopy(original)
        events = list(row.get("inputs") or [])
        events.append(row.get("actionEvent") or {})
        times = [WINDOW.numeric_time(event) for event in events]
        start = min(times, default=0.0)
        end = max(times, default=start)
        span = max(0.0, end - start)
        for event, timestamp in zip(events, times):
            event["at"] = cursor + max(0.0, timestamp - start)
        output.append(row)
        bridge = span / max(1, len(events) - 1) if span > 0 else 1.0
        cursor += span + max(1e-6, bridge)
    return output


def composite_runs(definitions, index, minimum, pool_independent_runs=False):
    samples = []
    for definition in definitions:
        app = definition["app"]
        tasks = definition["source_tasks"]
        for controller in CONTROLLERS:
            task_runs = [index[(app, controller)].get(task, []) for task in tasks]
            if pool_independent_runs:
                interactions = []
                source_run_ids = []
                for runs in task_runs:
                    for source in runs:
                        interactions.extend(source["interactions"])
                        source_run_ids.append(source["run_id"])
                if len(interactions) >= minimum:
                    samples.append({
                        "app": app,
                        "controller": controller,
                        "composite_task_id": definition["composite_task_id"],
                        "run_index": 1,
                        "source_tasks": tasks,
                        "source_run_ids": source_run_ids,
                        "interactions": rebase_interactions(interactions),
                    })
                continue
            run_count = min((len(runs) for runs in task_runs), default=0)
            for run_index in range(run_count):
                interactions = []
                source_run_ids = []
                for runs in task_runs:
                    source = runs[run_index]
                    interactions.extend(source["interactions"])
                    source_run_ids.append(source["run_id"])
                if len(interactions) < minimum:
                    continue
                samples.append({
                    "app": app,
                    "controller": controller,
                    "composite_task_id": definition["composite_task_id"],
                    "run_index": run_index + 1,
                    "source_tasks": tasks,
                    "source_run_ids": source_run_ids,
                    "interactions": rebase_interactions(interactions),
                })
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
    samples = composite_runs(
        definitions,
        interaction_index(args.interactions),
        args.max_prefix,
        pool_independent_runs=args.pool_independent_runs,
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
            "classifier_scaling": "fit StandardScaler on each training fold only for unbounded dimensionless fields",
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
