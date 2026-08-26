#!/usr/bin/env python3
"""Measure behavioral feature exposure around application actions."""

import argparse
import csv
import json
import math
from collections import defaultdict
from datetime import datetime
from pathlib import Path


OPERATORS = ("codex", "hermes", "human", "openclaw")
GROUPS = ("operation", "time", "space", "sequence", "recovery")


def parse_args():
    parser = argparse.ArgumentParser()
    parser.add_argument("--selected-runs", required=True)
    parser.add_argument("--interaction-root", required=True)
    parser.add_argument("--out", required=True)
    return parser.parse_args()


def read_csv(path):
    with open(path, newline="") as handle:
        return list(csv.DictReader(handle))


def write_csv(path, rows, fieldnames=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    if fieldnames is None:
        fieldnames = list(rows[0]) if rows else []
    with open(path, "w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def numeric_time(event):
    value = event.get("at")
    try:
        value = float(value)
        if math.isfinite(value):
            return value
    except (TypeError, ValueError):
        pass
    received = event.get("receivedAt")
    if received:
        try:
            return datetime.fromisoformat(received.replace("Z", "+00:00")).timestamp() * 1000
        except ValueError:
            pass
    return None


def event_kind(event):
    return str(event.get("kind") or event.get("type") or event.get("name") or "").lower()


def event_bucket(event):
    kind = event_kind(event).replace("_", "-")
    if "pointermove" in kind or "pointer-move" in kind:
        return "pointer_move"
    if "pointerdown" in kind or "pointer-down" in kind:
        return "pointer_down"
    if "pointerup" in kind or "pointer-up" in kind:
        return "pointer_up"
    if kind == "click":
        return "click"
    if "keydown" in kind or "key-down" in kind:
        return "key_down"
    if "keyup" in kind or "key-up" in kind:
        return "key_up"
    if "wheel" in kind:
        return "wheel"
    if "scroll" in kind:
        return "scroll"
    if "focus" in kind:
        return "focus"
    if any(token in kind for token in ("input", "text", "composition", "edit")):
        return "edit"
    return "other"


def pointer(event):
    point = event.get("pointer") or (event.get("data") or {}).get("pointer") or {}
    try:
        x = float(point.get("x", event.get("x")))
        y = float(point.get("y", event.get("y")))
    except (TypeError, ValueError):
        return None
    time = numeric_time(event)
    if not all(math.isfinite(value) for value in (x, y)) or time is None:
        return None
    return x, y, time


def target_key(event):
    data = event.get("data") or {}
    detail = event.get("detail") or {}
    target = event.get("target") or data.get("target") or detail.get("target") or {}
    bounds = event.get("targetBounds") or data.get("targetBounds") or detail.get("targetBounds") or {}
    values = (
        target.get("stableId"), target.get("role"), target.get("tag"),
        target.get("targetClass"), bounds.get("left"), bounds.get("top"),
    )
    if not any(value is not None and value != "" for value in values):
        return None
    return "|".join("" if value is None else str(value) for value in values)


def text_input_type(event):
    data = event.get("data") or {}
    text = event.get("text") or data.get("text") or {}
    return str(text.get("inputType") or data.get("inputType") or event.get("inputType") or "")


def phase(event):
    data = event.get("data") or {}
    detail = event.get("detail") or {}
    return str(event.get("phase") or data.get("phase") or detail.get("phase") or "").lower()


def exposure(interaction):
    inputs = interaction.get("inputs") or []
    buckets = [event_bucket(event) for event in inputs]
    recognized = [bucket for bucket in buckets if bucket != "other"]
    input_times = [numeric_time(event) for event in inputs]
    input_times = sorted(value for value in input_times if value is not None)
    action_time = numeric_time(interaction.get("actionEvent") or {})
    pointers = [point for point in (pointer(event) for event in inputs) if point is not None]

    targets = [key for key in (target_key(event) for event in inputs) if key is not None]
    repeated_target = any(left == right for left, right in zip(targets, targets[1:]))
    deletion = any("delete" in text_input_type(event).lower() for event in inputs)
    paste = any("insertfrompaste" in text_input_type(event).lower() for event in inputs)
    retry_action = any(
        token in str(interaction.get("action") or "").lower()
        for token in ("retry", "reopen", "refresh", "undo", "cancel")
    )
    waiting_gap = False
    if len(input_times) >= 2 and action_time is not None:
        duration = max(0.0, action_time - input_times[0])
        if duration > 0:
            waiting_gap = any(
                right - left > duration * 0.2
                for left, right in zip(input_times, input_times[1:])
            )

    flags = {
        "operation": len(recognized) >= 1,
        "time": len(input_times) >= 2 and action_time is not None,
        "space": len(pointers) >= 2,
        "sequence": len(recognized) >= 2,
        "recovery": any((deletion, paste, repeated_target, retry_action, waiting_gap)),
    }
    evidence = {
        "num_inputs": len(inputs),
        "num_recognized_inputs": len(recognized),
        "num_timestamped_inputs": len(input_times),
        "num_pointer_samples": len(pointers),
        "has_deletion": int(deletion),
        "has_paste": int(paste),
        "has_repeated_target": int(repeated_target),
        "has_retry_action": int(retry_action),
        "has_waiting_gap": int(waiting_gap),
    }
    return flags, evidence


def mean(values):
    return sum(values) / len(values) if values else 0.0


def std(values):
    if len(values) < 2:
        return 0.0
    center = mean(values)
    return math.sqrt(sum((value - center) ** 2 for value in values) / len(values))


def main():
    options = parse_args()
    selected_rows = read_csv(options.selected_runs)
    selected = {
        row.get("source_run_id") or row.get("run_id")
        for row in selected_rows
        if (row.get("source_run_id") or row.get("run_id"))
    }
    expected = {
        row.get("source_run_id") or row.get("run_id"): {
            "app": row["app"], "controller": row["controller"],
            "task_id": row.get("single_task_id") or row.get("task_id"),
        }
        for row in selected_rows
    }

    interaction_files = sorted(Path(options.interaction_root).rglob("interactions.jsonl"))
    found_runs = set()
    unique = {}
    source_files = defaultdict(set)
    for path in interaction_files:
        with open(path) as handle:
            for line in handle:
                try:
                    item = json.loads(line)
                except json.JSONDecodeError:
                    continue
                run_id = item.get("runId")
                if run_id not in selected:
                    continue
                interaction_id = item.get("interactionId") or f"{run_id}:{item.get('action')}:{len(unique)}"
                key = (run_id, interaction_id)
                unique.setdefault(key, item)
                found_runs.add(run_id)
                source_files[run_id].add(str(path))

    detail_rows = []
    for (run_id, interaction_id), item in sorted(unique.items()):
        meta = expected[run_id]
        flags, evidence = exposure(item)
        detail_rows.append({
            "app": meta["app"], "controller": meta["controller"],
            "task_id": meta["task_id"], "run_id": run_id,
            "interaction_id": interaction_id,
            "action": item.get("action") or item.get("rawAction") or "unknown",
            **{f"exposed_{group}": int(flags[group]) for group in GROUPS},
            **evidence,
        })

    grouped = defaultdict(list)
    for row in detail_rows:
        grouped[(row["app"], row["action"], row["controller"])].append(row)
    operator_rows = []
    for (app, action, controller), rows in sorted(grouped.items()):
        operator_rows.append({
            "app": app, "action": action, "controller": controller,
            "interactions": len(rows),
            **{
                f"exposure_{group}": mean([int(row[f"exposed_{group}"]) for row in rows])
                for group in GROUPS
            },
        })

    action_grouped = defaultdict(list)
    for row in operator_rows:
        action_grouped[(row["app"], row["action"])].append(row)
    balanced_rows = []
    weighted_rows = []
    for (app, action), rows in sorted(action_grouped.items()):
        controllers = sorted(row["controller"] for row in rows)
        balanced = {
            "app": app, "action": action,
            "operators_observed": len(controllers),
            "operator_list": ";".join(controllers),
            "four_operator_action": int(set(controllers) == set(OPERATORS)),
            "total_interactions": sum(int(row["interactions"]) for row in rows),
        }
        weighted = dict(balanced)
        for group in GROUPS:
            values = [float(row[f"exposure_{group}"]) for row in rows]
            balanced[f"exposure_{group}"] = mean(values)
            balanced[f"operator_std_{group}"] = std(values)
            weighted[f"exposure_{group}"] = sum(
                float(row[f"exposure_{group}"]) * int(row["interactions"])
                for row in rows
            ) / weighted["total_interactions"]
        balanced_rows.append(balanced)
        weighted_rows.append(weighted)

    primary = [row for row in balanced_rows if int(row["four_operator_action"]) == 1]
    heatmap_fields = ["app", "action", "total_interactions"] + [f"exposure_{group}" for group in GROUPS]
    heatmap_primary = [{field: row[field] for field in heatmap_fields} for row in primary]
    heatmap_all = [{field: row[field] for field in heatmap_fields} | {
        "operators_observed": row["operators_observed"],
        "operator_list": row["operator_list"],
    } for row in balanced_rows]

    app_summary = []
    for app in sorted({row["app"] for row in detail_rows}):
        app_detail = [row for row in detail_rows if row["app"] == app]
        app_primary = [row for row in primary if row["app"] == app]
        summary = {
            "app": app,
            "interactions": len(app_detail),
            "action_types_all": len({row["action"] for row in app_detail}),
            "action_types_four_operator": len(app_primary),
        }
        for group in GROUPS:
            summary[f"interaction_weighted_exposure_{group}"] = mean([
                int(row[f"exposed_{group}"]) for row in app_detail
            ])
            summary[f"four_operator_action_macro_exposure_{group}"] = mean([
                float(row[f"exposure_{group}"]) for row in app_primary
            ])
        app_summary.append(summary)

    missing_rows = []
    for run_id in sorted(selected - found_runs):
        missing_rows.append({"run_id": run_id, **expected[run_id]})

    out = Path(options.out)
    detail_fields = list(detail_rows[0]) if detail_rows else []
    write_csv(out / "interaction-exposure.csv", detail_rows, detail_fields)
    write_csv(out / "operator-action-exposure.csv", operator_rows)
    write_csv(out / "action-feature-exposure-balanced.csv", balanced_rows)
    write_csv(out / "action-feature-exposure-weighted-diagnostic.csv", weighted_rows)
    write_csv(out / "heatmap-primary-four-operator-actions.csv", heatmap_primary, heatmap_fields)
    write_csv(out / "heatmap-all-actions.csv", heatmap_all)
    write_csv(out / "app-summary.csv", app_summary)
    write_csv(out / "missing-selected-runs.csv", missing_rows,
              ["run_id", "app", "controller", "task_id"])

    report = {
        "protocol": "raw-observation presence per interaction; operator-specific rates followed by equal-weight operator macro average",
        "selected_runs": len(selected),
        "found_runs": len(found_runs),
        "missing_runs": len(selected - found_runs),
        "interaction_files_scanned": len(interaction_files),
        "unique_selected_interactions": len(detail_rows),
        "all_action_types": len(balanced_rows),
        "four_operator_action_types": len(primary),
        "exposure_definitions": {
            "operation": ">=1 recognized input event",
            "time": ">=2 timestamped input events and a timestamped action",
            "space": ">=2 pointer samples with coordinates and timestamps",
            "sequence": ">=2 recognized ordered input events",
            "recovery": "deletion, paste, repeated target, retry-like action, or a >20%-duration waiting gap",
        },
        "app_summary": app_summary,
    }
    out.mkdir(parents=True, exist_ok=True)
    (out / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
