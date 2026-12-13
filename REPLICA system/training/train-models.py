"""Fit Extra Trees per application and prefix, retaining source digests for overlap checks."""
import argparse
import json
from pathlib import Path
import sys
import joblib

root = next(p for p in Path(__file__).resolve().parents if (p/'config/feature-columns.json').is_file())
sys.path.insert(0, str(root/'analysis'))
from validate_executions import validate, source_ids, digest
from protocol import read_table, COLS, model

p = argparse.ArgumentParser()
p.add_argument('--features', required=True)
p.add_argument('--out', type=Path, required=True)
args = p.parse_args()
df = read_table(args.features)
if 'decision_model' not in df:
    raise ValueError('Missing recorded decision_model for training')
validate(df)
args.out.mkdir(parents=True,exist_ok=True)
records = []
for (app,k), rows in df.groupby(['app','window_k']):
    estimator = model().fit(rows[COLS].to_numpy(float), rows.controller)
    name = f'{app}-k{int(k)}.joblib'
    hashes = sorted(digest(s) for row in rows.itertuples() for s in source_ids(row))
    joblib.dump(dict(model=estimator, feature_columns=COLS, training_source_hashes=hashes,
                     missing_value=0, app=app, k=int(k)), args.out/name)
    records.append(dict(app=app,k=int(k),training_rows=len(rows),model=name))
(args.out/'manifest.json').write_text(json.dumps(records,indent=2)+'\n')
print('Saved',len(records),'Extra Trees models.')
