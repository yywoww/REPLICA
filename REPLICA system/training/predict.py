"""Predict with a trusted pretrained package using its exact feature order."""
import argparse
from pathlib import Path
import joblib
import numpy as np
import pandas as pd
p=argparse.ArgumentParser();p.add_argument('--model',required=True);p.add_argument('--features',required=True);p.add_argument('--out',required=True);a=p.parse_args()
b=joblib.load(a.model);d=pd.read_csv(a.features)
missing=set(b['feature_columns'])-set(d)
if missing:raise SystemExit('Required features missing: '+', '.join(sorted(missing)))
if 'app' in d and not d.app.eq(b['app']).all():raise SystemExit('Application does not match model')
if 'window_k' in d and not d.window_k.eq(b['k']).all():raise SystemExit('Window k does not match model')
out=d[[c for c in ['sample_id','app','run_id','window_k'] if c in d]].copy()
values = d[b['feature_columns']].apply(pd.to_numeric, errors='coerce').to_numpy(dtype=float)
invalid = np.argwhere(~np.isfinite(values))
if len(invalid):
    details = ', '.join(f"row {row + 2}, feature {b['feature_columns'][col]}" for row, col in invalid[:10])
    raise SystemExit('Invalid or missing numeric feature value: ' + details)
out['predicted']=b['model'].predict(values)
Path(a.out).parent.mkdir(parents=True,exist_ok=True);out.to_csv(a.out,index=False)
