#!/usr/bin/env python3
import argparse
import csv
import hashlib
import json
import math
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np


ROOT = next(p for p in Path(__file__).resolve().parents if (p / "config/feature-columns.json").is_file())
FEATURE_COLUMNS = json.loads((ROOT / "config/feature-columns.json").read_text())
EXPOSURE_PREFIXES = {
    "operation": "op_", "time": "time_", "space": "space_",
    "sequence": "seq_", "recovery": "recovery_",
}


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
TRANSITION_TYPES = (
    "pointer_move_to_pointer_down", "pointer_down_to_pointer_up",
    "pointer_up_to_click", "focus_to_edit", "key_down_to_key_up",
    "edit_to_key_down", "edit_to_action", "pointer_up_to_action",
)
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


def finite_number(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def recorded_time(event):
    return finite_number(event.get("at"))


def numeric_time(event):
    timestamp = recorded_time(event)
    return timestamp if timestamp is not None else finite_number(event.get("seq")) or 0.0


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
    p = event.get("pointer") or event.get("data", {}).get("pointer") or event.get("detail", {}).get("pointer") or {}
    x = finite_number(p.get("x", event.get("x", event.get("data", {}).get("x"))))
    y = finite_number(p.get("y", event.get("y", event.get("data", {}).get("y"))))
    if x is not None and y is not None:
        return x, y, numeric_time(event)
    return None


def viewport_diag(events):
    for event in events:
        w = event.get("windowBounds") or event.get("data", {}).get("windowBounds") or event.get("detail", {}).get("windowBounds")
        if w:
            width, height = finite_number(w.get("width")), finite_number(w.get("height"))
            if width is not None and height is not None and width > 0 and height > 0:
                return math.hypot(width, height)
    return None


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
    if raw in TARGET_TYPES:
        return raw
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


def edit_operation(event):
    return str(event.get("text", {}).get("inputType")
               or event.get("data", {}).get("inputType") or event.get("inputType") or "").lower()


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


def row_for_window(app, run_id, task_id, interactions, k, *, exposure=None):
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
    def same_segment(a,b):
        return a.get('_source_segment') == b.get('_source_segment')
    intervals = [max(0.0, numeric_time(b)-numeric_time(a)) for a,b in zip(all_events,all_events[1:])]
    ordered_actions=sorted(actions,key=numeric_time)
    action_intervals = [max(0.0,numeric_time(b)-numeric_time(a)) for a,b in zip(ordered_actions,ordered_actions[1:])]
    input_to_action_delays = []
    interaction_gaps = []
    for interaction, action in zip(interactions, actions):
        at = recorded_time(action)
        if at is None:
            continue
        prior = sorted(
            t for event in (interaction.get("inputs") or [])
            if (t := recorded_time(event)) is not None and t <= at
        )
        if prior:
            input_to_action_delays.append(at - prior[-1])
            local_times = prior + [at]
            interaction_gaps.extend(b - a for a, b in zip(local_times, local_times[1:]))

    buckets = [bucket(e) for e in all_events]
    bucket_counts = Counter(buckets)
    total_events = max(1, len(all_events))
    input_bucket_counts = Counter(bucket(e) for e in inputs)
    total_inputs = max(1, len(inputs))
    action_type_counts = Counter(action_type(action_id(i)) for i in interactions)
    target_events = [e for e in inputs if target_key(e) != "|||||"]
    categorized_targets = [
        category for event in inputs
        if (category := target_type(event)) != "other" or target_key(event) != "|||||"
    ]
    target_types = Counter(categorized_targets)
    target_pairs=[(a,b) for a,b in zip(target_events,target_events[1:]) if same_segment(a,b)]
    target_switches = sum(target_key(a)!=target_key(b) for a,b in target_pairs)
    repeated_targets = sum(target_key(a)==target_key(b) for a,b in target_pairs)

    pointer_events = [(e, point) for e in inputs if (point := pointer(e)) is not None]
    pointers = [point for _, point in pointer_events]
    pointer_sources = [e.get('_source_segment') for e, _ in pointer_events]
    diag = viewport_diag(all_events)
    segments = []
    for i,(left, right) in enumerate(zip(pointers, pointers[1:])):
        if pointer_sources[i]!=pointer_sources[i+1]:continue
        dist = math.hypot(right[0] - left[0], right[1] - left[1])
        dt = max(1e-6, right[2] - left[2])
        segments.append((dist, dt))
    path_length = sum(d for d, _ in segments)
    displacement=0.0
    for source in dict.fromkeys(pointer_sources):
        points=[p for p,s in zip(pointers,pointer_sources) if s==source]
        if len(points)>1:displacement+=math.hypot(points[-1][0]-points[0][0],points[-1][1]-points[0][1])
    speeds = [min(10.0, (d / diag) / (dt / duration)) for d, dt in segments] if diag else []
    turns = []
    for i,(a, b, c) in enumerate(zip(pointers, pointers[1:], pointers[2:])):
        if len(set(pointer_sources[i:i+3]))!=1:continue
        ang1 = math.atan2(b[1] - a[1], b[0] - a[0])
        ang2 = math.atan2(c[1] - b[1], c[0] - b[0])
        diff = abs(ang2 - ang1)
        if diff > math.pi:
            diff = 2 * math.pi - diff
        turns.append(diff / math.pi)
    scroll_mag = 0.0
    scroll_observed = False
    previous_scroll_top = None
    previous_source=None
    for e in inputs:
        if e.get('_source_segment')!=previous_source:previous_scroll_top=None
        previous_source=e.get('_source_segment')
        wheel = e.get("wheel") or e.get("data", {}).get("wheel") or e.get("detail", {}).get("wheel") or {}
        scroll = e.get("scroll") or e.get("data", {}).get("scroll") or e.get("detail", {}).get("scroll") or {}
        wheel_delta = finite_number(wheel.get("deltaY", e.get("deltaY", e.get("data", {}).get("deltaY"))))
        if wheel_delta is not None:
            scroll_mag += abs(wheel_delta)
            scroll_observed = True
        target_top = finite_number(scroll.get("targetTop", scroll.get("scrollTop",
            e.get("targetScrollTop", e.get("data", {}).get("targetScrollTop")))))
        if target_top is not None:
            if previous_scroll_top is not None:
                scroll_mag += abs(target_top - previous_scroll_top)
                scroll_observed = True
            previous_scroll_top = target_top

    transitions = Counter(f"{bucket(a)}_to_{bucket(b)}" for a,b in zip(all_events,all_events[1:]))
    total_transitions = max(1, sum(transitions.values()))
    action_types = [action_type(action_id(i)) for i in interactions]
    action_transitions = Counter(f"{a}_to_{b}" for i,(a,b) in enumerate(zip(action_types,action_types[1:])))
    total_action_transitions = max(1, sum(action_transitions.values()))
    edits = [e for e in inputs if bucket(e) == "edit"]
    deletions = [
        e for e in edits
        if any(x in edit_operation(e) for x in ("delete", "undo", "redo", "replacement"))
    ]
    pastes = [
        e for e in edits
        if "paste" in edit_operation(e)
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
    row["space_pointer_path_ratio"] = path_length / diag if diag else 0.0
    row["space_pointer_displacement_ratio"] = displacement / diag if diag else 0.0
    row["space_path_efficiency"] = displacement / path_length if path_length > 0 else 0.0
    row["space_trajectory_length_ratio"] = path_length / displacement if displacement > 0 else 0.0
    row["space_speed_mean"] = mean(speeds)
    row["space_speed_std"] = std(speeds)
    row["space_speed_max"] = max(speeds) if speeds else 0.0
    row["space_curvature_mean"] = mean(turns)
    row["space_curvature_std"] = std(turns)
    row["space_scroll_magnitude_ratio"] = scroll_mag / diag if diag else 0.0
    row["space_target_switch_ratio"] = target_switches / max(1,len(target_pairs))
    for name in TARGET_TYPES:
        row[f"space_target_type_ratio_{name}"] = target_types[name] / max(1, len(categorized_targets))

    # 4. Interaction sequence.
    row["seq_transition_entropy"] = entropy(transitions)
    for name in TRANSITION_TYPES:
        row[f"seq_transition_{name}"] = transitions[name] / total_transitions
    row["seq_action_transition_entropy"] = entropy(action_transitions)
    valid_action_pairs=[(i,a,b) for i,(a,b) in enumerate(zip(action_types,action_types[1:]))]
    row["seq_repeated_action_type_ratio"] = sum(a==b for i,a,b in valid_action_pairs)/max(1,len(valid_action_pairs))
    # Largest temporally contiguous input burst; never bridge atomic sources.
    ordered_inputs = sorted(inputs, key=numeric_time)
    burst_size = largest_burst = 1 if ordered_inputs else 0
    for left, right in zip(ordered_inputs, ordered_inputs[1:]):
        if same_segment(left, right) and numeric_time(right) - numeric_time(left) <= duration * 0.05:
            burst_size += 1
        else:
            burst_size = 1
        largest_burst = max(largest_burst, burst_size)
    row["seq_input_burstiness"] = largest_burst / len(inputs) if len(inputs) > 1 else 0.0

    # 5. Recovery behavior.
    row["recovery_deletion_ratio"] = len(deletions) / max(1, len(edits))
    row["recovery_paste_ratio"] = len(pastes) / max(1, len(edits))
    row["recovery_repeated_target_ratio"] = repeated_targets / max(1,len(target_pairs))
    retry_pairs=[(i,a,b) for i,(a,b) in enumerate(zip(action_types,action_types[1:]))]
    row["recovery_retry_like_action_ratio"] = sum(a==b and 0<=numeric_time(actions[i+1])-numeric_time(actions[i])<=duration*.2 for i,a,b in retry_pairs) / max(1,len(retry_pairs))
    recovery_wait = sum(gap for gap in interaction_gaps if gap > pause_threshold)
    row["recovery_waiting_ratio"] = recovery_wait / duration
    # Namespace ratios group Action identifiers by their first component.
    prefixes = [action_id(i).split('.')[0] for i in interactions]
    known = 'conversation message composer product search sku favorite cart checkout payment category customer draft discount image_preview room timeline post status social other'.split()
    counts = Counter(p if p in known else 'other' for p in prefixes)
    for prefix in known:
        row[f'op_action_prefix_ratio_{prefix}'] = counts[prefix] / max(1, len(prefixes))
    row['seq_repeated_action_prefix_ratio'] = sum(prefixes[i]==prefixes[i+1] for i,a,b in valid_action_pairs)/max(1,len(valid_action_pairs))
    metadata={key:value for key,value in row.items() if not key.startswith(('op_','time_','space_','seq_','recovery_'))}
    metadata.update({key:row[key] for key in FEATURE_COLUMNS})
    if exposure is not None:
        valid = set()
        input_kinds = [kind for kind in input_bucket_counts if kind not in {"other", "action"}]
        # The closing Action defines the stratum, so its label and singleton count
        # cannot by themselves expose a composition feature within that stratum.
        if input_kinds:
            valid.update(f"op_input_ratio_{kind}" for kind in input_kinds)
            valid.update(f"op_ratio_{kind}" for kind in input_kinds)
            valid.update(("op_input_per_action", "op_event_entropy"))

        timestamps = [recorded_time(event) for event in all_events]
        observed_gaps = [right - left for left, right in zip(timestamps, timestamps[1:])
                         if left is not None and right is not None]
        if observed_gaps:
            valid.update(("time_event_interval_mean_ratio", "time_event_interval_median_ratio",
                          "time_event_interval_max_ratio", "time_pause_ratio"))
        if len(observed_gaps) >= 2:
            valid.add("time_event_interval_std_ratio")
            if any(gap > 0 for gap in observed_gaps):
                valid.add("time_event_interval_cv")
        if input_to_action_delays:
            valid.update(("time_input_to_action_delay_mean_ratio", "time_input_to_action_delay_max_ratio"))
        if interaction_gaps:
            valid.add("recovery_waiting_ratio")

        if diag and segments:
            valid.update(("space_pointer_path_ratio", "space_pointer_displacement_ratio"))
            timed_segments = 0
            for (left, _), (right, _) in zip(pointer_events, pointer_events[1:]):
                start, end = recorded_time(left), recorded_time(right)
                if same_segment(left, right) and start is not None and end is not None and end > start:
                    timed_segments += 1
            if timed_segments:
                valid.update(("space_speed_mean", "space_speed_max"))
            if timed_segments >= 2:
                valid.add("space_speed_std")
        if path_length > 0:
            valid.add("space_path_efficiency")
        if displacement > 0:
            valid.add("space_trajectory_length_ratio")
        if turns:
            valid.add("space_curvature_mean")
        if len(turns) >= 2:
            valid.add("space_curvature_std")
        if diag and scroll_observed:
            valid.add("space_scroll_magnitude_ratio")
        valid.update(f"space_target_type_ratio_{kind}" for kind in target_types)
        if target_pairs:
            valid.update(("space_target_switch_ratio", "recovery_repeated_target_ratio"))

        # A recorded transition can support its own ratio. Entropy needs more
        # than one transition, and burstiness needs recorded intra-Input timing.
        observed_pairs = [
            (left, right) for left, right, left_kind, right_kind
            in zip(all_events, all_events[1:], buckets, buckets[1:])
            if "other" not in (left_kind, right_kind)
        ]
        sources = {bucket(left) for left, _ in observed_pairs}
        destinations = {bucket(right) for _, right in observed_pairs}
        for name in TRANSITION_TYPES:
            source, destination = name.split("_to_")
            if source in sources and destination in destinations:
                valid.add(f"seq_transition_{name}")
        if len(observed_pairs) >= 2:
            valid.add("seq_transition_entropy")
        if any(left.get("layer") == right.get("layer") == "input"
               and same_segment(left, right)
               and recorded_time(left) is not None and recorded_time(right) is not None
               for left, right in observed_pairs):
            valid.add("seq_input_burstiness")
        if any(edit_operation(event) for event in edits):
            valid.update(("recovery_deletion_ratio", "recovery_paste_ratio"))

        valid.intersection_update(FEATURE_COLUMNS)
        exposure.update({group: any(field.startswith(prefix) for field in valid)
                         for group, prefix in EXPOSURE_PREFIXES.items()})
        exposure.update(
            valid_features=sorted(valid),
            num_inputs=len(inputs),
            num_recognized_inputs=sum(input_bucket_counts[kind] for kind in input_kinds),
            num_timestamped_inputs=sum(recorded_time(event) is not None for event in inputs),
            num_pointer_samples=len(pointers),
            has_deletion=int(bool(deletions)), has_paste=int(bool(pastes)),
            has_repeated_target=int(bool(repeated_targets)),
            has_retry_action=int(row["recovery_retry_like_action_ratio"] > 0),
            has_waiting_gap=int(recovery_wait > 0),
        )
    return metadata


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
