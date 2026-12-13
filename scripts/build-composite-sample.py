"""Build one public composite and its selected-window vector."""
import argparse
import importlib.util
import json
from pathlib import Path

root = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "composition", root / "analysis/build-composite-window-features.py"
)
composition = importlib.util.module_from_spec(spec)
spec.loader.exec_module(composition)


def build(source, out, k):
    rows = [json.loads(line) for line in source.read_text().splitlines() if line.strip()]
    app, task, controller = (rows[0][key] for key in ("app", "taskId", "controller"))
    if len(rows) < k or any(
        (r["app"], r["taskId"], r["controller"]) != (app, task, controller) for r in rows
    ):
        raise ValueError("Expected one composite with at least k interactions")
    composite = composition.rebase_interactions(rows)
    run_id = f"{task}-{controller}"
    features = composition.WINDOW.row_for_window(app, run_id, task, composite[:k], k)
    out.mkdir(parents=True, exist_ok=True)
    (out / "composite.jsonl").write_text(
        "".join(json.dumps(row, ensure_ascii=True) + "\n" for row in composite)
    )
    composition.WINDOW.write_csv(out / "features.csv", [features])
    return features


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--k", type=int, required=True, choices=range(1, 6))
    args = parser.parse_args()
    build(args.source, args.out, args.k)
