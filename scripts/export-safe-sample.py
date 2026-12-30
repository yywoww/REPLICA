"""Allowlist exporter for public interaction examples, not full-fidelity replay."""
import argparse
import hashlib
import json
import math
from pathlib import Path

p=argparse.ArgumentParser();p.add_argument('input');p.add_argument('output');a=p.parse_args()
if Path(a.input).resolve()==Path(a.output).resolve():raise ValueError('Input and output must differ')
rows=[json.loads(s) for s in Path(a.input).read_text().splitlines() if s.strip()]
catalog_root=Path(__file__).resolve().parents[1]/'REPLICA system'/'applications'
catalogs={p.parent.name:{v['actionId'] for v in json.loads(p.read_text())['actions']} for p in catalog_root.glob('*/action-catalog.json')}
def ident(s):return 'id-'+hashlib.sha256(str(s).encode()).hexdigest()[:20]
origins={}
for r in rows:
    times=[float(e['at']) for e in r.get('inputs',[])+[r.get('actionEvent',{})] if isinstance(e.get('at'),(int,float))]
    if times:origins[r['runId']]=min(origins.get(r['runId'],float('inf')),min(times))
def event(e,origin,action=False):
    o={'layer':'action' if action else 'input','at':max(0,float(e.get('at',origin))-origin)}
    if not math.isfinite(o['at']):raise ValueError('Nonfinite event time')
    kinds={'pointermove','pointerdown','pointerup','click','keydown','keyup','wheel','scroll','focus','blur','input','beforeinput','change','edit'}
    if not action:o['kind']=e.get('kind') if e.get('kind') in kinds else 'other'
    cat=e.get('target',{}).get('controlKind','other')
    o['target']={'controlKind':cat if cat in {'button','input','link','choice','tab','image','container','other'} else 'other'}
    pt=e.get('pointer',{});bounds=e.get('windowBounds',{})
    w,h=bounds.get('width',0),bounds.get('height',0)
    if isinstance(w,(int,float)) and isinstance(h,(int,float)) and w>0 and h>0 and isinstance(pt.get('x'),(int,float)) and isinstance(pt.get('y'),(int,float)) and all(math.isfinite(v) for v in [w,h,pt['x'],pt['y']]):
        o['pointer']={'x':pt['x']/w,'y':pt['y']/h};o['windowBounds']={'width':1,'height':1}
    edit=e.get('text') if isinstance(e.get('text'),dict) else {}
    input_type=edit.get('inputType',e.get('inputType'))
    allowed={'insertText','insertFromPaste','insertCompositionText','deleteContentBackward','deleteContentForward','deleteByCut','historyUndo','historyRedo','insertReplacementText'}
    if input_type in allowed:o['inputType']=input_type
    lengths={}
    for k in ['lengthBefore','lengthAfter','lengthDelta','previousLength','nextLength','delta']:
        v=edit.get(k,e.get(k))
        if isinstance(v,(int,float)) and not isinstance(v,bool) and math.isfinite(v):lengths[k]=v
    if lengths:o['text']=lengths
    for name,keys in [('wheel',['deltaX','deltaY','deltaMode']),('scroll',['scrollTop','scrollLeft'])]:
        source=e.get(name) if isinstance(e.get(name),dict) else {}
        values={k:source.get(k,e.get(k)) for k in keys}
        values={k:v for k,v in values.items() if isinstance(v,(int,float)) and not isinstance(v,bool) and math.isfinite(v)}
        if values:o[name]=values
    return o
out=[]
for r in rows:
    if r['app'] not in catalogs:raise ValueError('Unsupported application')
    if r['controller'] not in {'human','codex','hermes','openclaw'}:raise ValueError('Unsupported operator')
    action=r['action']
    if action not in catalogs[r['app']]:raise ValueError('Action must belong to the application catalog')
    origin=origins.get(r['runId'],0)
    out.append(dict(app=r['app'],controller=r['controller'],runId=ident(r['runId']),taskId=ident(r.get('taskId')),interactionId=ident(r.get('interactionId')),action=action,inputs=[event(e,origin) for e in r.get('inputs',[])],actionEvent=dict(event(r.get('actionEvent',{}),origin,True),name='invoked',detail={'actionId':action})))
Path(a.output).write_text(''.join(json.dumps(r)+'\n' for r in out))
print('Exported',len(out),'allowlisted interactions')
