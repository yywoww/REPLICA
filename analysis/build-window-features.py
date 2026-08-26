#!/usr/bin/env python3
import argparse
import csv
import hashlib
import json
import math
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np


BUCKETS = [
    "pointer_move",
    "pointer_down",
    "pointer_up",
    "click",
    "key_down",
    "key_up",
    "wheel",
    "scroll",
    "focus",
    "edit",
    "action",
    "other",
]

TARGET_TYPES = ["button", "input", "link", "choice", "tab", "image", "container", "other"]
ACTION_TYPES = [
    "conversation.open", "conversation.open_direct", "conversation.open_group",
    "conversation.open_room", "conversation.search_open", "conversation.search_submit",
    "conversation.info_open", "conversation.mark_read", "conversation.notification_toggle",
    "conversation.pin_toggle", "message.send", "message.scroll_history",
    "message.status_check", "composer.emoji_open", "product.list_open",
    "product.search_open", "product.search_submit", "product.open", "search.open",
    "search.submit", "sku.panel_open", "sku.select", "favorite.add",
    "favorite.remove", "cart.open", "cart.add", "cart.quantity_change",
    "cart.selection_change", "cart.clear", "cart.remove", "category.open",
    "checkout.open", "image_preview.open", "image_preview.close", "discount.edit",
    "customer.panel_open", "customer.search", "customer.select", "customer.clear",
    "draft.list_open", "draft.save", "draft.restore", "draft.delete",
    "payment.method_select", "payment.amount_enter", "payment.complete",
    "payment.cancel", "timeline.open", "notifications.open", "profile.open",
    "status.interact", "status.reply", "status.boost", "status.unboost",
    "status.favorite", "status.unfavorite", "status.bookmark", "status.unbookmark",
    "status.publish", "status.delete", "account.follow", "social.mutate", "other",
]


def parse_args():
    parser = argparse.ArgumentParser()
    parser.add_argument("--interactions", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--k", type=int, default=5)
    return parser.parse_args()


def numeric_time(event):
    try:
        return float(event.get("at"))
    except (TypeError, ValueError):
        pass
    try:
        return float(event.get("seq", 0))
    except (TypeError, ValueError):
        return 0.0


def event_kind(event):
    return str(event.get("kind") or event.get("type") or event.get("name") or "").lower()


def bucket(event):
    if event.get("layer") == "action":
        return "action"
    kind = event_kind(event)
    if "pointermove" in kind or "pointer_move" in kind or "pointer-move" in kind:
        return "pointer_move"
    if "pointerdown" in kind or "pointer_down" in kind or "pointer-down" in kind:
        return "pointer_down"
    if "pointerup" in kind or "pointer_up" in kind or "pointer-up" in kind:
        return "pointer_up"
    if kind == "click":
        return "click"
    if "keydown" in kind or "key_down" in kind or "key-down" in kind:
        return "key_down"
    if "keyup" in kind or "key_up" in kind or "key-up" in kind:
        return "key_up"
    if "wheel" in kind:
        return "wheel"
    if "scroll" in kind:
        return "scroll"
    if "focus" in kind:
        return "focus"
    if "input" in kind or "text" in kind or "composition" in kind or "edit" in kind:
        return "edit"
    return "other"


def pointer(event):
    p = event.get("pointer") or event.get("data", {}).get("pointer") or {}
    try:
        x = float(p.get("x", event.get("x", event.get("data", {}).get("x"))))
        y = float(p.get("y", event.get("y", event.get("data", {}).get("y"))))
        return x, y, numeric_time(event)
    except (TypeError, ValueError):
        return None


def viewport_diag(events, pointers):
    for event in events:
        w = event.get("windowBounds") or event.get("data", {}).get("windowBounds") or event.get("detail", {}).get("windowBounds")
        if w:
            try:
                width, height = float(w.get("width")), float(w.get("height"))
                if width > 0 and height > 0:
                    return math.hypot(width, height)
            except (TypeError, ValueError):
                pass
    if len(pointers) >= 2:
        xs = [p[0] for p in pointers]
        ys = [p[1] for p in pointers]
        diag = math.hypot(max(xs) - min(xs), max(ys) - min(ys))
        if diag > 0:
            return diag
    return 1.0


def action_id(interaction):
    return str(interaction.get("action") or interaction.get("rawAction") or interaction.get("raw_action") or "unknown")


def action_type(action):
    return action if action in ACTION_TYPES else "other"


def target_key(event):
    target = event.get("target") or event.get("data", {}).get("target") or event.get("detail", {}).get("target") or {}
    bounds = event.get("targetBounds") or event.get("data", {}).get("targetBounds") or event.get("detail", {}).get("targetBounds") or {}
    return "|".join([
        str(target.get("stableId", "")),
        str(target.get("role", "")),
        str(target.get("tag", "")),
        str(target.get("targetClass", "")),
        str(bounds.get("left", "")),
        str(bounds.get("top", "")),
    ])


def target_type(event):
    target = event.get("target") or event.get("data", {}).get("target") or event.get("detail", {}).get("target") or {}
    raw = str(target.get("controlKind") or target.get("role") or target.get("tag") or "unknown").lower()
    if any(x in raw for x in ["button", "option", "menuitem"]):
        return "button"
    if any(x in raw for x in ["input", "textarea", "textbox", "searchbox"]):
        return "input"
    if "link" in raw or raw == "a":
        return "link"
    if any(x in raw for x in ["checkbox", "radio", "switch"]):
        return "choice"
    if "tab" in raw:
        return "tab"
    if "img" in raw or "image" in raw:
        return "image"
    if any(x in raw for x in ["div", "span", "li", "listbox", "group"]):
        return "container"
    return "other"


def mean(values):
    return float(np.mean(values)) if values else 0.0


def std(values):
    return float(np.std(values)) if len(values) > 1 else 0.0


def median(values):
    return float(np.median(values)) if values else 0.0


def entropy(counts):
    total = sum(counts.values())
    if total <= 0:
        return 0.0
    value = 0.0
    for count in counts.values():
        p = count / total
        if p > 0:
            value -= p * math.log2(p)
    return value / math.log2(max(2, len(counts)))


def build_windows(interactions_path, k):
    groups = defaultdict(list)
    with open(interactions_path) as f:
        for line in f:
            if not line.strip():
                continue
            row = json.loads(line)
            app = str(row.get("app") or "unknown")
            run_id = str(row.get("runId") or "unknown")
            task_id = str(row.get("taskId") or "unknown")
            action_seq = row.get("source", {}).get("actionSeq", row.get("actionEvent", {}).get("seq", 0))
            groups[(app, run_id, task_id)].append((float(action_seq), row))
    windows = []
    for (app, run_id, task_id), rows in groups.items():
        rows.sort(key=lambda item: item[0])
        selected = [row for _, row in rows[:k]]
        if selected:
            windows.append((app, run_id, task_id, selected))
    return windows


def row_for_window(app, run_id, task_id, interactions, k):
    inputs, actions, all_events = [], [], []
    for interaction in interactions:
        inp = interaction.get("inputs") or []
        act = interaction.get("actionEvent") or {}
        inputs.extend(inp)
        actions.append(act)
        all_events.extend(inp + [act])
    all_events.sort(key=numeric_time)
    times = [numeric_time(e) for e in all_events]
    duration = max(times) - min(times) if len(times) >= 2 else 1.0
    duration = max(duration, 1.0)
    intervals = [max(0.0, times[i] - times[i - 1]) for i in range(1, len(times))]
    input_times = sorted(numeric_time(e) for e in inputs)
    action_times = sorted(numeric_time(e) for e in actions)
    action_intervals = [max(0.0, action_times[i] - action_times[i - 1]) for i in range(1, len(action_times))]
    input_to_action_delays = []
    for action in actions:
        at = numeric_time(action)
        prior = [t for t in input_times if t <= at]
        if prior:
            input_to_action_delays.append(max(0.0, at - prior[-1]))

    buckets = [bucket(e) for e in all_events]
    bucket_counts = Counter(buckets)
    total_events = max(1, len(all_events))
    input_bucket_counts = Counter(bucket(e) for e in inputs)
    total_inputs = max(1, len(inputs))
    action_type_counts = Counter(action_type(action_id(i)) for i in interactions)
    target_events = [e for e in inputs if target_key(e) != "|||||"]
    target_types = Counter(target_type(e) for e in target_events)
    target_switches = sum(1 for a, b in zip(target_events, target_events[1:]) if target_key(a) != target_key(b))
    repeated_targets = sum(1 for a, b in zip(target_events, target_events[1:]) if target_key(a) == target_key(b))

    pointers = [p for p in (pointer(e) for e in inputs) if p is not None]
    diag = viewport_diag(all_events, pointers)
    segments = []
    for left, right in zip(pointers, pointers[1:]):
        dist = math.hypot(right[0] - left[0], right[1] - left[1])
        dt = max(1e-6, right[2] - left[2])
        segments.append((dist, dt))
    path_length = sum(d for d, _ in segments)
    displacement = math.hypot(pointers[-1][0] - pointers[0][0], pointers[-1][1] - pointers[0][1]) if len(pointers) >= 2 else 0.0
    speeds = [min(10.0, (d / diag) / (dt / duration)) for d, dt in segments]
    turns = []
    for a, b, c in zip(pointers, pointers[1:], pointers[2:]):
        ang1 = math.atan2(b[1] - a[1], b[0] - a[0])
        ang2 = math.atan2(c[1] - b[1], c[0] - b[0])
        diff = abs(ang2 - ang1)
        if diff > math.pi:
            diff = 2 * math.pi - diff
        turns.append(diff / math.pi)
    scroll_mag = 0.0
    previous_scroll_top = None
    for e in inputs:
        wheel = e.get("wheel") or e.get("data", {}).get("wheel") or {}
        scroll = e.get("scroll") or e.get("data", {}).get("scroll") or {}
        scroll_mag += abs(float(wheel.get("deltaY", e.get("deltaY", e.get("data", {}).get("deltaY", 0))) or 0))
        target_top = scroll.get("targetTop", e.get("targetScrollTop", e.get("data", {}).get("targetScrollTop")))
        try:
            target_top = float(target_top)
            if previous_scroll_top is not None:
                scroll_mag += abs(target_top - previous_scroll_top)
            previous_scroll_top = target_top
        except (TypeError, ValueError):
            pass

    transitions = Counter(f"{a}_to_{b}" for a, b in zip(buckets, buckets[1:]))
    total_transitions = max(1, sum(transitions.values()))
    action_types = [action_type(action_id(i)) for i in interactions]
    action_transitions = Counter(f"{a}_to_{b}" for a, b in zip(action_types, action_types[1:]))
    total_action_transitions = max(1, sum(action_transitions.values()))
    edits = [e for e in inputs if bucket(e) == "edit"]
    deletions = [
        e for e in edits
        if any(x in str(e.get("text", {}).get("inputType") or e.get("data", {}).get("inputType") or e.get("inputType") or "").lower()
               for x in ["delete", "undo", "redo", "replacement"])
    ]
    pastes = [
        e for e in edits
        if "paste" in str(e.get("text", {}).get("inputType") or e.get("data", {}).get("inputType") or e.get("inputType") or "").lower()
    ]
    pause_threshold = duration * 0.2
    pause_time = sum(v for v in intervals if v > pause_threshold)

    row = {
        "sample_id": hashlib.sha256(f"{app}|{run_id}|{task_id}|{k}".encode()).hexdigest()[:16],
        "window_id": hashlib.sha256(f"{app}|{run_id}|{task_id}|{k}".encode()).hexdigest()[:16],
        "app": app,
        "controller": str(interactions[0].get("controller") or infer_controller(run_id)),
        "task_id": task_id,
        "run_id": run_id,
        "window_k": k,
        "observed_actions": len(interactions),
    }

    # 1. Operation composition.
    for name in BUCKETS:
        row[f"op_ratio_{name}"] = bucket_counts[name] / total_events
        row[f"op_input_ratio_{name}"] = input_bucket_counts[name] / total_inputs
    for name in ACTION_TYPES:
        row[f"op_action_type_ratio_{name}"] = action_type_counts[name] / max(1, len(interactions))
    row["op_event_entropy"] = entropy(bucket_counts)
    row["op_action_entropy"] = entropy(action_type_counts)
    row["op_input_per_action"] = len(inputs) / max(1, len(interactions))
    row["op_unique_action_ratio"] = len(set(action_types)) / max(1, len(action_types))

    # 2. Temporal rhythm.
    row["time_event_interval_mean_ratio"] = mean(intervals) / duration
    row["time_event_interval_std_ratio"] = std(intervals) / duration
    row["time_event_interval_cv"] = std(intervals) / mean(intervals) if mean(intervals) > 0 else 0.0
    row["time_event_interval_median_ratio"] = median(intervals) / duration
    row["time_event_interval_max_ratio"] = (max(intervals) if intervals else 0.0) / duration
    row["time_action_interval_mean_ratio"] = mean(action_intervals) / duration
    row["time_action_interval_cv"] = std(action_intervals) / mean(action_intervals) if mean(action_intervals) > 0 else 0.0
    row["time_input_to_action_delay_mean_ratio"] = mean(input_to_action_delays) / duration
    row["time_input_to_action_delay_max_ratio"] = (max(input_to_action_delays) if input_to_action_delays else 0.0) / duration
    row["time_pause_ratio"] = pause_time / duration

    # 3. Spatial interaction.
    row["space_pointer_path_ratio"] = path_length / diag
    row["space_pointer_displacement_ratio"] = displacement / diag
    row["space_path_efficiency"] = displacement / path_length if path_length > 0 else 0.0
    row["space_trajectory_length_ratio"] = path_length / displacement if displacement > 0 else 0.0
    row["space_speed_mean"] = mean(speeds)
    row["space_speed_std"] = std(speeds)
    row["space_speed_max"] = max(speeds) if speeds else 0.0
    row["space_curvature_mean"] = mean(turns)
    row["space_curvature_std"] = std(turns)
    row["space_scroll_magnitude_ratio"] = scroll_mag / diag
    row["space_target_switch_ratio"] = target_switches / max(1, len(target_events) - 1)
    for name in TARGET_TYPES:
        row[f"space_target_type_ratio_{name}"] = target_types[name] / max(1, len(target_events))

    # 4. Interaction sequence.
    row["seq_transition_entropy"] = entropy(transitions)
    for name in [
        "pointer_move_to_pointer_down",
        "pointer_down_to_pointer_up",
        "pointer_up_to_click",
        "focus_to_edit",
        "key_down_to_key_up",
        "edit_to_key_down",
        "edit_to_action",
        "pointer_up_to_action",
    ]:
        row[f"seq_transition_{name}"] = transitions[name] / total_transitions
    row["seq_action_transition_entropy"] = entropy(action_transitions)
    row["seq_repeated_action_type_ratio"] = sum(1 for a, b in zip(action_types, action_types[1:]) if a == b) / max(1, len(action_types) - 1)
    row["seq_input_burstiness"] = max(input_bucket_counts.values()) / total_inputs if input_bucket_counts else 0.0

    # 5. Recovery behavior.
    row["recovery_deletion_ratio"] = len(deletions) / max(1, len(edits))
    row["recovery_paste_ratio"] = len(pastes) / max(1, len(edits))
    row["recovery_repeated_target_ratio"] = repeated_targets / max(1, len(target_events) - 1)
    row["recovery_retry_like_action_ratio"] = sum(1 for a, b in zip(action_types, action_types[1:]) if a == b) / max(1, len(action_types) - 1)
    row["recovery_waiting_ratio"] = pause_time / duration
    return row


def infer_controller(run_id):
    lower = run_id.lower()
    for name in ["openclaw", "hermes", "human", "codex"]:
        if name in lower:
            return name
    return "unknown"


def write_csv(path, rows):
    headers = list(rows[0].keys()) if rows else ["empty"]
    with open(path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=headers)
        writer.writeheader()
        writer.writerows(rows)


def main():
    args = parse_args()
    windows = build_windows(args.interactions, args.k)
    rows = [row_for_window(app, run_id, task_id, interactions, args.k) for app, run_id, task_id, interactions in windows]
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    write_csv(out / f"window-features-k{args.k}.csv", rows)
    summary = {
        "schemaVersion": "replica-window-feature-summary-v1",
        "interactionWindowK": args.k,
        "windows": len(rows),
        "byControllerApp": {},
        "outputs": {
            "features": str(out / f"window-features-k{args.k}.csv"),
        },
    }
    counts = Counter((row["controller"], row["app"]) for row in rows)
    summary["byControllerApp"] = [
        {"controller": c, "app": a, "windows": n}
        for (c, a), n in sorted(counts.items())
    ]
    (out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
