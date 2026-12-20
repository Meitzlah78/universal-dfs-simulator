"""Dec 19 known-outcome TUNING oracle diagnostic only; no fitted challenger."""
import base64,csv,glob,io,json,re,time,zipfile,collections
import numpy as np,pandas as pd
from pathlib import Path
import argparse,sys,tempfile
parser=argparse.ArgumentParser(description='Previously inspected TUNING archive only; oracle diagnostics, not a trained model')
parser.add_argument('archive');parser.add_argument('standings');args=parser.parse_args()
z=zipfile.ZipFile(args.archive)
_module_dir=tempfile.TemporaryDirectory();Path(_module_dir.name,'simmah_field_construction.py').write_bytes(z.read('implementation/simmah_field_construction.py'));sys.path.insert(0,_module_dir.name)
p=pd.read_csv(z.open('player_pool.csv')); slots=['QB','RB1','RB2','WR1','WR2','WR3','TE','FLEX','D']
d=dict(json.loads(z.read('solver/explicit_context.json'))['value']);w=np.load(io.BytesIO(base64.b64decode(d['ownership_weights']['value'])),allow_pickle=False)
original=list(csv.reader(io.StringIO(z.read('inputs/original_active_slate.csv').decode('utf-8-sig')))); ix=next(i for i,x in enumerate(original) if 'Player ID + Player Name' in x);head=original[ix]; col={k:head.index(k) for k in ['Id','Salary','Position','Team','Game']}; salary={x[col['Id']]:int(x[col['Salary']]) for x in original[ix+1:] if len(x)>col['Salary'] and x[col['Id']] and x[col['Salary']].isdigit()}; pos={x[col['Id']]:x[col['Position']] for x in original[ix+1:] if len(x)>col['Salary'] and x[col['Id']] and x[col['Salary']].isdigit()}
team={x[col['Id']]:x[col['Team']] for x in original[ix+1:] if len(x)>col['Salary'] and x[col['Id']] and x[col['Salary']].isdigit()};game={x[col['Id']]:x[col['Game']] for x in original[ix+1:] if len(x)>col['Salary'] and x[col['Id']] and x[col['Salary']].isdigit()}
actual=[];seen=set();coverage=0;outpool=collections.Counter();pool_ids=set(p.FD_ID)
for r in csv.reader(open(args.standings,encoding='utf-8-sig')):
 if not r[1].isdigit():continue
 coverage+=1
 assert r[1] not in seen;seen.add(r[1])
 if not r[4]:continue
 ms=[re.fullmatch(r'(QB|RB|WR|TE|D) (.+) \((\d+-\d+)\)',s) for s in r[4].split(', ')]
 assert len(ms)==9 and all(ms);ids=[m[3] for m in ms]
 assert len(set(ids))==9 and all(m[1]==pos[m[3]] for m in ms)
 rc=collections.Counter(pos[i] for i in ids); assert rc['QB']==rc['D']==1 and rc['RB']>=2 and rc['WR']>=3 and rc['TE']>=1
 s=sum(salary[i] for i in ids); assert s<=60000 and max(collections.Counter(team[i] for i in ids).values())<=4 and len(set(game[i] for i in ids))>=2
 dst=next(i for i in ids if pos[i]=='D');actual.append((s,dst));outpool.update(i for i in ids if i not in pool_ids)
assert len(actual)/coverage>=.98
print('valid',len(actual),'outside model pool slots',sum(outpool.values()),'outside IDs',len(outpool),flush=True)
names=dict(zip(p.Name,p.FD_ID))
source=z.read('implementation/simmah_classic_field.py').decode();ns={};exec(compile(source.replace('(60000,59000,4)','(60000,0,4)').replace('probability=np.array([acceptance.get(int(s),.01 if s>=58000 else .002) for s in total])','probability=np.ones(n)'),'<unbiased salary support probe>','exec'),ns)
def coarse(s):
 return 'below59000' if s<59000 else str(s)
def diagnostic(f, name, label_fn):
 a=collections.Counter(label_fn(s,dst) for s,dst in actual);q=collections.Counter(label_fn(s,names[dst]) for s,dst in zip(f.Salary,f.D))
 a={k:v/len(actual) for k,v in a.items()};missing=sum(v for k,v in a.items() if k not in q)
 multipliers=np.array([a.get(label_fn(s,names[dst]),0)/q[label_fn(s,names[dst])] for s,dst in zip(f.Salary,f.D)])
 if multipliers.sum()==0:raise ValueError('No support')
 normalized=multipliers/multipliers.sum();ratio=1/(normalized@normalized)/len(f);mx=normalized.max()*len(f)
 print(name, {'unsupported_target_mass_pct':100*missing,'conditional_ess_ratio':ratio,'conditional_max_weight_multiple':mx,'ess_pass':ratio>=.2,'max_pass':mx<=20,'exact_supported':missing<1e-12},flush=True)
 return {'unsupported_mass_pct':100*missing,'ess_ratio':float(ratio),'max_multiple':float(mx)}

from scipy.stats import wasserstein_distance
altered=source.replace('(60000,59000,4)','(60000,0,4)').replace('probability=np.array([acceptance.get(int(s),.01 if s>=58000 else .002) for s in total])','probability=np.ones(n)')
early=altered.replace('for slot,choices in enumerate(eligible):','order=[0,8,1,2,3,4,5,6,7]\n        for draw_index,slot in enumerate(order):\n            choices=eligible[slot]\n            remaining=order[draw_index+1:]').replace('picks[:,:slot,None]','picks[:,:,None]').replace('minimum[slot+1:].sum()','minimum[remaining].sum()').replace('maximum[slot+1:].sum()','maximum[remaining].sum()')
assert early!=altered
actual_dst=collections.Counter(dst for s,dst in actual)
dst_ids={r.Name:r.FD_ID for r in p.itertuples() if r.Position=='D'}
print('actual DST', {name:round(100*actual_dst[id]/len(actual),2) for name,id in dst_ids.items()},flush=True)
cached={}
for label,code,uniform in [('DST last, original weights',altered,False),('DST last, uniform DST weights',altered,True),('DST second, original weights',early,False),('DST second, uniform DST weights',early,True)]:
 ns3={};exec(compile(code,'<probe sampler>','exec'),ns3);weights=w.copy()
 if uniform:
  ix=np.flatnonzero(p.Position.to_numpy()=='D');weights[ix]=weights[ix].sum()/len(ix)
 t=time.perf_counter();f=ns3['build_full_roster_field'](p,weights,slots,15000,rng=np.random.default_rng(d['field_seed']),platform='FanDuel');elapsed=time.perf_counter()-t
 pp=p.set_index('Name')
 for rr in f[slots].itertuples(index=False,name=None):
  assert len(set(rr))==9 and sum(pp.at[n,'Salary'] for n in rr)<=60000 and max(collections.Counter(pp.at[n,'Team'] for n in rr).values())<=4
  assert len({pp.at[n,'Game'] for n in rr})==2 and all(pp.at[n,'Position'] in ('RB','WR','TE') if sl=='FLEX' else pp.at[n,'Position']==sl.rstrip('123') for sl,n in zip(slots,rr))
 own=f.D.value_counts(normalize=True); mae=np.mean([abs(100*own.get(name,0)-100*actual_dst[id]/len(actual)) for name,id in dst_ids.items()])
 print(label,{'seconds':elapsed,'proposals':f.attrs['proposals'],'unique':len({tuple(sorted(rr)) for rr in f[slots].itertuples(index=False,name=None)}),'salary_W1':wasserstein_distance([s for s,dst in actual],f.Salary),'DST_MAE_pp':mae,'DST_pct':{name:round(100*own.get(name,0),2) for name in dst_ids}},flush=True)
 diagnostic(f,'DST only',lambda s,dst:dst)
 diagnostic(f,'coarse salary x DST',lambda s,dst:(coarse(s),dst))
