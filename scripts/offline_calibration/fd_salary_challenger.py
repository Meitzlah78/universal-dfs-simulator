"""Offline, prior-date salary-only challenger, not live generator.
Run: python fd_salary_challenger.py --pair standings.csv solver.zip --pair later.csv later.zip [--rank].
Each input pair is original standings CSV and solver ZIP. No raw data output.
"""
import argparse, collections as C, csv, datetime as dt, hashlib, io, json, re, time, zipfile
from zoneinfo import ZoneInfo
import numpy as np
from scipy.stats import wasserstein_distance

CAP=60000
BINS=np.array([0,1,500,1000,2000,3000,5000,10000,20000,60001])
SLOTS=['MVP']+[f'FLEX{i}' for i in range(1,6)]
ROLES=['MVP']+['FLEX']*5
def records(z,n): return list(csv.DictReader(io.StringIO(z.read(n).decode('utf-8-sig'))))
def check(z):
    m=json.loads(z.read('manifest.json'))
    for n,v in m['files'].items():
        if hashlib.sha256(z.read(n)).hexdigest()!=v['sha256']: raise ValueError('Hash mismatch: '+n)
    return m
def histogram(s): return np.histogram(CAP-np.asarray(s),BINS)[0]/len(s)
def load(csvpath,zippath):
    z=zipfile.ZipFile(zippath); m=check(z)
    if 'original_build.zip' in z.namelist(): z=zipfile.ZipFile(io.BytesIO(z.read('original_build.zip')));m=check(z)
    cid=m['contest_id']; prefix=cid.split('-')[0]
    rows=list(csv.reader(io.StringIO(z.read('inputs/original_active_slate.csv').decode('utf-8-sig'))))
    hdr=next(r for r in rows if 'Player ID + Player Name' in r)
    cols={k:hdr.index(k) for k in ('Id','Salary','MVP 1.5x Salary','Team','Position')}
    pool={}
    for r in rows:
        if len(r)>max(cols.values()) and re.fullmatch(prefix+r'-\d+',r[cols['Id']]):
            i=r[cols['Id']]; value=(int(r[cols['Salary']]),int(r[cols['MVP 1.5x Salary']]),r[cols['Team']],r[cols['Position']])
            if i in pool and pool[i]!=value: raise ValueError('conflicting salary ID')
            pool[i]=value
    p=records(z,'player_pool.csv'); names={r['Name']:r['FD_ID'] for r in p}
    if len(names)!=len(p) or len(set(names.values()))!=len(p):raise ValueError('ambiguous archived player IDs')
    for r in p:
        if pool[r['FD_ID']][0]!=float(r['Salary']):raise ValueError('archived salary disagreement')
    data=list(csv.DictReader(open(csvpath,encoding='utf-8-sig')));info={r['Contest Info']:r['Contest Value'] for r in data if r['Contest Info']}
    lock=dt.datetime.strptime(info['Start Time'],'%Y-%m-%d %H:%M:%S ET').replace(tzinfo=ZoneInfo('America/New_York')); capture=dt.datetime.fromisoformat(m['captured_at_utc'])
    if capture>=lock: raise ValueError('post-lock archive')
    if len(data)!=int(info['Seats Filled']) or len(set(r['EntryId'] for r in data))!=len(data):raise ValueError('invalid entry coverage or duplicate ID')
    scores={}; official={}
    for r in data:
        if r['Player']:
            i=re.search(r'\((\d+-\d+)\)$',r['Player']).group(1);role=r['Roster Position']
            if i not in pool or float(r['Salary'])!=pool[i][role=='MVP']:raise ValueError('official salary mismatch')
            scores[role,i]=float(r['FPTS']);official[role,i]=float(r['%Drafted'].strip('%'))
    def canon(ids): return (ids[0],*sorted(ids[1:]))
    def sal(k):
        if len(k)!=6 or len(set(k))!=6 or len({pool[i][2] for i in k})!=2:raise ValueError('illegal roster')
        s=pool[k[0]][1]+sum(pool[i][0] for i in k[1:])
        if s>CAP:raise ValueError('cap')
        return s
    def score(k):
        total=0
        for role,i in zip(ROLES,k):
            if (role,i) in scores: total+=scores[role,i]
            elif role=='MVP' and ('FLEX',i) in scores:total+=1.5*scores['FLEX',i]
            elif role=='FLEX' and ('MVP',i) in scores:total+=scores['MVP',i]/1.5
            else:raise ValueError('Missing actual points')
        return total
    actual=[];ap=[];validkeys=[];bad=C.Counter();oc=C.Counter();max_score_diff=0.
    for r in data:
        if not r['Lineup']:bad['blank']+=1;continue
        ms=[re.fullmatch(r'(MVP|FLEX) (.+) \((\d+-\d+)\)',s) for s in r['Lineup'].split(', ')]
        try:
            if not all(ms) or C.Counter(x[1] for x in ms)!={'MVP':1,'FLEX':5}:raise ValueError('slots')
            k=canon([next(x[3] for x in ms if x[1]=='MVP')]+[x[3] for x in ms if x[1]=='FLEX']);s=sal(k);p=score(k)
            max_score_diff=max(max_score_diff,abs(p-float(r['Points'])))
        except (ValueError,KeyError) as e:bad['invalid']+=1;continue
        actual.append(s);ap.append(float(r['Points']));validkeys.append(k);oc.update(zip(ROLES,k))
    coverage=len(actual)/(len(data)-bad['blank'])
    if not 0.98<=coverage<=1:raise ValueError('coverage below 98%')
    if max_score_diff>0.011:raise ValueError('actual score reconstruction mismatch')
    def oppkey(r):return canon([names[r[s]] for s in SLOTS])
    op=records(z,'opponent_field.csv'); keys=[oppkey(r) for r in op]; os=np.array([sal(k) for k in keys]); assert np.array_equal(os,[float(r['Salary']) for r in op])
    oppts=np.array([score(k) for k in keys])
    # Maintain exact counts by MVP team, number on MVP team, and QB/pass-catcher stack count.
    def group(k):
        team=pool[k[0]][2]; stacks=sum(sum(pool[i][2]==pool[q][2] and pool[i][3] in ('WR','TE') for i in k) for q in k if pool[q][3]=='QB')
        return (team,sum(pool[i][2]==team for i in k),stacks)
    groups=[group(k) for k in keys]
    cand=records(z,'scored_lineups.csv'); ckeys=[oppkey(r) for r in cand]
    cpts=np.array([score(k) for k in ckeys])
    def own_mae(role):
        return np.mean([abs(oc[role,i]*100/len(actual)-v) for (r,i),v in official.items() if r==role])
    return dict(cid=cid,lock=lock,capture=capture,coverage=coverage,actual=np.array(actual),ap=np.array(ap),validkeys=validkeys,actualown=oc,keys=keys,os=os,oppts=oppts,groups=groups,pool=pool,ckeys=ckeys,cpts=cpts,names=names,z=z,max_score_diff=max_score_diff,official_mae={r:own_mae(r) for r in ('MVP','FLEX')},bad=dict(bad))
def indices(salary, groups, target, seed, mix=.8):
    """Systematic resampling within exact groups; uniform baseline is identity as a multiset.
    Positive mixture retains every archived lineup's proposal support; no hard floor."""
    rng=np.random.default_rng(seed);out=[];mass=0.
    bidx=np.searchsorted(BINS,CAP-np.asarray(salary),side='right')-1
    by=C.defaultdict(list)
    for i,g in enumerate(groups):by[g].append(i)
    for g,ix in sorted(by.items()):
        ix=np.array(ix);cnt=np.bincount(bidx[ix],minlength=len(target));support=cnt>0
        t=target*support;mass+=len(ix)*(1-t.sum())/len(salary)
        if t.sum()==0: t=cnt/cnt.sum()
        else:t=t/t.sum()
        w=(1-mix)/len(ix)+mix*t[bidx[ix]]/cnt[bidx[ix]]
        cdf=np.cumsum(w);cdf[-1]=1
        u=(np.arange(len(ix))+rng.random())/len(ix)
        out.extend(ix[np.searchsorted(cdf,u,side='right')])
    return np.array(out),mass
def metrics(d,ix):
    keys=[d['keys'][i] for i in ix];s=d['os'][ix];p=d['oppts'][ix];occ=C.Counter((r,i) for k in keys for r,i in zip(ROLES,k));n=len(ix)
    return dict(unused_mean=float(np.mean(CAP-s)),salary_w1=float(wasserstein_distance(s,d['actual'])),tail_5000=float(np.mean(CAP-s>=5000)),ownership_mae_pp={r:float(np.mean([abs(occ[r,i]*100/n-d['actualown'][r,i]*100/len(d['actual'])) for i in d['pool']])) for r in ('MVP','FLEX')},score_quantile_errors=(np.quantile(p,[.9,.99,.999])-np.quantile(d['ap'],[.9,.99,.999])).tolist(),score_mean_error=float(p.mean()-d['ap'].mean()),duplicate_excess=float(1-len(set(keys))/len(keys)))
def rank_top1(d,ix):
    n=np.load(io.BytesIO(d['z'].read('solver/evaluation_outcomes.npz')),allow_pickle=False)
    x=n['values']; ids={d['names'][name]:i for i,name in enumerate(n['names'])}
    oi=np.array([[ids[i] for i in d['keys'][j]] for j in ix]);ci=np.array([[ids[i] for i in k] for k in d['ckeys']])
    hits=np.zeros(len(ci));n_top=max(1,int(np.ceil(len(ix)*.01)))
    def points(v,k):
        return v[:,k].sum(axis=2)+.5*v[:,k[:,0]]
    for start in range(0,len(x),128):
        v=x[start:start+128]; f=points(v,oi);threshold=np.partition(f,len(ix)-n_top,axis=1)[:,len(ix)-n_top]
        hits+=(points(v,ci)>threshold[:,None]).sum(axis=0)
    return hits/len(x)
def experiment(training,d,rank):
    if not training or any(t['lock'].date()>=d['lock'].date() or t['cid']==d['cid'] for t in training):raise ValueError('training must precede test')
    target=np.mean([histogram(t['actual']) for t in training],axis=0)
    base,_=indices(d['os'],d['groups'],target,1729,mix=0.)
    chal,missing=indices(d['os'],d['groups'],target,1729)
    assert len(base)==len(chal)==len(d['os']) and np.array_equal(np.sort(base),np.arange(len(base)))
    assert C.Counter(d['groups'][i] for i in chal)==C.Counter(d['groups'])
    b=metrics(d,base);c=metrics(d,chal);res=dict(test=d['cid'],training=[t['cid'] for t in training],classification='TUNING chronological diagnostic only',coverage=d['coverage'],actual_unused_mean=float(np.mean(CAP-d['actual'])),target_histogram=target.tolist(),baseline=b,challenger=c,unsupported_target_mass=missing,group_counts_preserved=True)
    if rank:
        b_rank=rank_top1(d,base);c_rank=rank_top1(d,chal);cutoff=np.sort(d['ap'])[-int(np.ceil(len(d['ap'])*.01))]
        res['top150_unconstrained_ranking_diagnostic']={k:int(np.sum(d['cpts'][np.argsort(-r,kind='stable')[:150]]>=cutoff-1e-7)) for k,r in [('baseline',b_rank),('challenger',c_rank)]}
    return res
if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--pair',nargs=2,action='append',required=True,metavar=('CSV','ZIP'));p.add_argument('--rank',action='store_true');args=p.parse_args();start=time.perf_counter()
    ds=sorted([load(*pair) for pair in args.pair],key=lambda d:d['lock']);print(json.dumps(dict(version=1,inputs=[dict(cid=d['cid'],capture=d['capture'].isoformat(),lock=d['lock'].isoformat(),coverage=d['coverage'],blank=d['bad'].get('blank',0),official_mae=d['official_mae'],max_score_diff=d['max_score_diff']) for d in ds],bins=BINS.tolist(),results=[experiment(ds[:i],d,args.rank) for i,d in enumerate(ds) if i],runtime_seconds=time.perf_counter()-start),indent=2))
