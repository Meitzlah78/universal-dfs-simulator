"""TUNING-only salary/DST oracle reweighting; not a prior-trained model."""
import base64,csv,io,json,re,time,zipfile,collections,argparse,sys,tempfile
from pathlib import Path
import numpy as np,pandas as pd
from scipy.stats import wasserstein_distance
parser=argparse.ArgumentParser();parser.add_argument('archive');parser.add_argument('standings');args=parser.parse_args()
z=zipfile.ZipFile(args.archive);tmp=tempfile.TemporaryDirectory();Path(tmp.name,'simmah_field_construction.py').write_bytes(z.read('implementation/simmah_field_construction.py'));sys.path.insert(0,tmp.name)
p=pd.read_csv(z.open('player_pool.csv'));slots=['QB','RB1','RB2','WR1','WR2','WR3','TE','FLEX','D'];n=15000;sample_n=10000
d=dict(json.loads(z.read('solver/explicit_context.json'))['value']);w=np.load(io.BytesIO(base64.b64decode(d['ownership_weights']['value'])),allow_pickle=False)
original=list(csv.reader(io.StringIO(z.read('inputs/original_active_slate.csv').decode('utf-8-sig'))));ix=next(i for i,x in enumerate(original) if 'Player ID + Player Name' in x);head=original[ix];col={k:head.index(k) for k in ['Id','Salary','Position','Team','Game']};pool={x[col['Id']]:{k:x[j] for k,j in col.items()} for x in original[ix+1:] if len(x)>col['Salary'] and x[col['Id']] and x[col['Salary']].isdigit()}
actual=[];fp={};actual_scores=[];entries=set();actual_slots=[]
for r in csv.reader(open(args.standings,encoding='utf-8-sig')):
 if not r[1].isdigit():continue
 assert r[1] not in entries;entries.add(r[1])
 if r[7]:
  i=re.search(r'\((\d+-\d+)\)$',r[7]).group(1);fp[i]=float(r[10]) if r[10] not in ('','null') else 0.
 if not r[4]:continue
 ms=[re.fullmatch(r'(QB|RB|WR|TE|D) (.+) \((\d+-\d+)\)',s) for s in r[4].split(', ')];assert len(ms)==9 and all(ms)
 ids=tuple(m[3] for m in ms);assert len(set(ids))==9 and all(m[1]==pool[m[3]]['Position'] for m in ms)
 assert [pool[i]['Position'] for i in ids[:7]]==['QB','RB','RB','WR','WR','WR','TE'] and pool[ids[7]]['Position'] in {'RB','WR','TE'} and pool[ids[8]]['Position']=='D'
 assert max(collections.Counter(pool[i]['Team'] for i in ids).values())<=4 and len({pool[i]['Game'] for i in ids})==2
 s=sum(int(pool[i]['Salary']) for i in ids);assert s<=60000
 actual.append((s,ids[-1],tuple(sorted(ids))));actual_slots.append(ids);actual_scores.append(float(r[3]))
assert len(actual)/len(entries)>=.98
assert max(abs(sum(fp[i] for i in ids)-score) for ids,score in zip(actual_slots,actual_scores))<1e-6
actual_scores=np.array(actual_scores);actual_salary=np.array([x[0] for x in actual]);owned=collections.Counter(i for ids in actual_slots for i in ids);flex=collections.Counter(ids[7] for ids in actual_slots);names=dict(zip(p.Name,p.FD_ID));pos={i:pool[i]['Position'] for i in pool};active=set(names.values())
def coarse(s):return 'below59000' if s<59000 else str(s)
target=collections.Counter((coarse(s),dst) for s,dst,k in actual)
source=z.read('implementation/simmah_classic_field.py').decode()
assert source.count('(60000,59000,4)')==1
early=source.replace('(60000,59000,4)','(60000,0,4)').replace('probability=np.array([acceptance.get(int(s),.01 if s>=58000 else .002) for s in total])','probability=np.ones(n)').replace('for slot,choices in enumerate(eligible):','order=[0,8,1,2,3,4,5,6,7]\n        for draw_index,slot in enumerate(order):\n            choices=eligible[slot]\n            remaining=order[draw_index+1:]').replace('picks[:,:slot,None]','picks[:,:,None]').replace('minimum[slot+1:].sum()','minimum[remaining].sum()').replace('maximum[slot+1:].sum()','maximum[remaining].sum()')
base_ns={};exec(compile(source,'<archive>','exec'),base_ns);t=time.perf_counter();a=base_ns['build_full_roster_field'](p,w,slots,n,rng=np.random.default_rng(d['field_seed']),platform='FanDuel');a_time=time.perf_counter()-t;arch=pd.read_json(io.StringIO(d['field_proposals']['value']),orient='table');assert a[arch.columns].equals(arch)
ns={};exec(compile(early,'<early DST>','exec'),ns);t=time.perf_counter();f=ns['build_full_roster_field'](p,w,slots,n,rng=np.random.default_rng(d['field_seed']),platform='FanDuel');gen_time=time.perf_counter()-t;t=time.perf_counter()
keys=[(coarse(s),names[dst]) for s,dst in zip(f.Salary,f.D)];freq=collections.Counter(keys)
assert not set(target)-set(freq)
weight=np.array([target.get(k,0)/freq[k] for k in keys],float);weight/=weight.sum()
ess=1/(weight@weight)/len(weight);max_multiple=weight.max()*len(weight)
canonical=[tuple(sorted(names[x] for x in r)) for r in f[slots].itertuples(index=False,name=None)];m=collections.defaultdict(float)
for k,v in zip(canonical,weight):m[k]+=v
canonical_max=max(m.values())*len(m)
# Resample independent uniform draws from fixed weights with an explicit shared seed.
draw=np.random.default_rng(123).random(sample_n);sel=np.searchsorted(np.cumsum(weight),draw).clip(max=len(f)-1);u=(draw*len(f)).astype(int);weighted=f.iloc[sel];unweighted=f.iloc[u];weight_time=time.perf_counter()-t
actual_sample=np.random.default_rng(123).choice(len(actual),sample_n,replace=False);actual_unique=len({actual[i][2] for i in actual_sample})
def metrics(label,frame):
 rows=[tuple(names[x] for x in r) for r in frame[slots].itertuples(index=False,name=None)]
 for ids in rows:
  assert len(ids)==len(set(ids))==9 and sum(int(pool[i]['Salary']) for i in ids)<=60000 and max(collections.Counter(pool[i]['Team'] for i in ids).values())<=4 and len({pool[i]['Game'] for i in ids})==2
  assert [pos[i] for i in ids[:7]]==['QB','RB','RB','WR','WR','WR','TE'] and pos[ids[7]] in ['RB','WR','TE'] and pos[ids[8]]=='D'
 cnt=collections.Counter(i for ids in rows for i in ids);fl=collections.Counter(ids[7] for ids in rows);sc=np.array([sum(fp[i] for i in ids) for ids in rows])
 errs={k:float(np.mean([abs(100*cnt[i]/len(rows)-100*owned[i]/len(actual)) for i in active if pos[i]==k])) for k in ['QB','RB','WR','TE','D']}
 errs['FLEX']=float(np.mean([abs(100*fl[i]/len(rows)-100*flex[i]/len(actual)) for i in active if pos[i] in ['RB','WR','TE']]))
 return {'label':label,'rows':len(rows),'salary_W1':float(wasserstein_distance(actual_salary,frame.Salary)),'ownership_mae_active':float(np.mean([abs(100*cnt[i]/len(rows)-100*owned[i]/len(actual)) for i in active])),'position_mae':errs,'unique':len({tuple(sorted(ids)) for ids in rows}),'score_mean':float(sc.mean()),'score_p90_p99_p999':np.quantile(sc,[.9,.99,.999]).tolist()}
report={'split':'TUNING','actual_coverage':len(actual)/len(entries),'actual_valid':len(actual),'actual_sample_unique':actual_unique,'actual_score_mean':actual_scores.mean(),'actual_score_p90_p99_p999':np.quantile(actual_scores,[.9,.99,.999]).tolist(),'A_proposal_seconds':a_time,'A_proposals':a.attrs['proposals'],'early_proposal_seconds':gen_time,'early_proposals':f.attrs['proposals'],'oracle_weight_and_sample_seconds':weight_time,'row_ess':ess,'row_max_weight_multiple':max_multiple,'canonical_max_weight_multiple_vs_uniform_unique':canonical_max,'canonical_max_mass':max(m.values()),'metrics':[metrics('archived final opponent field',pd.read_csv(z.open('opponent_field.csv'))),metrics('early unweighted shared draws',unweighted),metrics('early salary_DST oracle draws',weighted)]}
print(json.dumps(report,indent=2))
