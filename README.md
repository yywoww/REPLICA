# REPLICA

Passive operator identification from application-side Input and Action events in five desktop applications.

## Setup

Run from the artifact root with Python 3.10+. Raw telemetry extraction also requires Node.js 18+.

```bash
python3 -m pip install -r config/analysis-requirements.txt
```

## Run the samples

```bash
python3 scripts/build-composite-sample.py --source samples/element/EC01/source-interactions.jsonl --out example --k 2
```

## Training and evaluation

Supply extracted atomic interactions as `INTERACTIONS.jsonl` and a `PAIRS.csv` with these columns.
`app,controller,composite_task_id,task_id,round,run_id,participant_id,decision_model`.
The main evaluation expects 400 independent composite executions per app, rounds 1–10, stable anonymous human participant IDs, and Qwen3-VL-235B agent runs.

```bash
python3 analysis/build-composite-window-features.py --interactions INTERACTIONS.jsonl --definitions tasks/composite_tasks/source-task-mapping.csv --run-pairing PAIRS.csv --out features
F=features/composite-window-features.csv
python3 analysis/train-models.py --features "$F" --out models
python3 analysis/evaluate-classifiers.py --features "$F" --out results/candidates
bash evaluation/RQ1/run.sh results/RQ1 --features "$F"
bash evaluation/RQ2/run.sh results/RQ2 --features "$F"
bash evaluation/RQ3/run.sh results/RQ3 --features "$F"
python3 evaluation/observations.py --features "$F" --interactions INTERACTIONS.jsonl --out results/observations
```

## Cross-configuration evaluation

Provide one Qwen3.8-Flash run per task and agent in `EXTERNAL.jsonl` and `EXTERNAL-PAIRS.csv`.

```bash
python3 analysis/build-composite-window-features.py --external --interactions EXTERNAL.jsonl --definitions tasks/composite_tasks/source-task-mapping.csv --run-pairing EXTERNAL-PAIRS.csv --out external-features
python3 evaluation/cross-configuration.py --features external-features/composite-window-features.csv --models models --out results/cross-configuration
```

## Timing evaluation

Provide one independent Qwen3-VL-235B execution per task and agent in `TEST.jsonl` and `TEST-PAIRS.csv`. Use five complete Element recordings per agent for `ELEMENT-CONTINUOUS.jsonl`.

```bash
python3 evaluation/timing.py --experiment fixed --interactions TEST.jsonl --run-pairing TEST-PAIRS.csv --models models --out results/fixed
python3 evaluation/timing.py --experiment random --interactions TEST.jsonl --run-pairing TEST-PAIRS.csv --models models --out results/random
python3 evaluation/timing.py --experiment continuous --interactions ELEMENT-CONTINUOUS.jsonl --models models --out results/continuous
```

## License

Original REPLICA code is licensed under the MIT License in [LICENSE](LICENSE). Third-party components retain the licenses stated in their source files and in `LICENSES/`.
