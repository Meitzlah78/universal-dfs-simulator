"""Offline FD NFL full roster replay; no generator or production edits.
Usage: python fd_full_salary_challenger.py --pair standings.csv solver.zip [--pair ...].
Only same slate class, earlier dates train; all inspected contests are TUNING.
"""
import argparse, collections as C, csv, datetime as dt, hashlib, io, json, re, time, zipfile
from zoneinfo import ZoneInfo
import numpy as np
from scipy.stats import wasserstein_distance
from fd_salary_challenger import check, records

CAP=60000
BINS=np.array([0,1,200,300,400,500,750,1000,1500,2500,5000,10000,60001])
SLOTS=('QB','RB1','RB2','WR1','WR2','WR3','TE','FLEX','D')
ROLES=('QB','RB','RB','WR','WR','WR','TE','FLEX','D')
TOKEN=re.compile(r'(QB|RB|WR|TE|D|DEF|DST) (.+?) \((\d+-\d+)\)')
def position(s): return 'D' if s in ('D','DEF','DST') else s
def canon(k): return tuple(sorted(k))
def validate(k,pool):
    if len(k)!=9 or len(set(k))!=9: raise ValueError('duplicate or missing IDs')
    ps=[pool[i][1] for i in k]
    if any(p!=r and not(r=='FLEX' and p in ('RB','WR','TE')) for p,r in zip(ps,ROLES)):raise ValueError('slots')
    teams=C.Counter(pool[i][2] for i in k)
    if max(teams.values())>4 or len(teams)<3:raise ValueError('teams')
    s=sum(pool[i][0] for i in k)
    if s>CAP:raise ValueError('cap')
    return s
def parse(line,pool):
    parts=line.split(', ')
    matches=[TOKEN.fullmatch(x) for x in parts]
    if len(matches)!=9 or not all(matches):raise ValueError('syntax')
    ids=tuple(m[3] for m in matches)
    if any(position(m[1])!=pool[i][1] for m,i in zip(matches,ids)):raise ValueError('role id mismatch')
    return ids,validate(ids,pool)
def group(k,pool):
    team=pool[k[0]][2]; opp=pool[k[0]][3]
    counts=C.Counter(pool[i][2] for i in k)
    return (team,sum(pool[i][2]==team and pool[i][1] in ('WR','TE') for i in k),counts[team],counts[opp],tuple(sorted(counts.values())))
def hist(s):return np.histogram(CAP-s,BINS)[0]/len(s)
def resample(s,groups,target,seed=1729,mix=.8):
    rng=np.random.default_rng(seed);out=[];missing=0.
    b=np.searchsorted(BINS,CAP-s,side='right')-1
    by=C.defaultdict(list)
    for i,g in enumerate(groups):by[g].append(i)
    for g,ix in sorted(by.items()):
        ix=np.array(ix);cnt=np.bincount(b[ix],minlength=len(target));t=target*(cnt>0)
        missing+=len(ix)*(1-t.sum())/len(s)
        t=t/t.sum() if t.sum() else cnt/cnt.sum()
        w=(1-mix)/len(ix)+mix*t[b[ix]]/cnt[b[ix]]
        cdf=np.cumsum(w);cdf[-1]=1
        out.extend(ix[np.searchsorted(cdf,(np.arange(len(ix))+rng.random())/len(ix),side='right')])
    return np.array(out),missing
def load(csvpath,zippath):
    start=time.perf_counter()
    with zipfile.ZipFile(zippath) as outer:
        m=check(outer)
        z=zipfile.ZipFile(io.BytesIO(outer.read('original_build.zip'))) if 'original_build.zip' in outer.namelist() else outer
        m=check(z);cid=m['contest_id'];prefix=cid.split('-')[0]
        rows=list(csv.reader(io.StringIO(z.read('inputs/original_active_slate.csv').decode('utf-8-sig'))))
        hdr=next(r for r in rows if 'Player ID + Player Name' in r)
        cols=[hdr.index(k) for k in ('Id','Salary','Position','Team','Opponent')]
        pool={}
        for r in rows:
            if len(r)>max(cols) and re.fullmatch(prefix+r'-\d+',r[cols[0]]):
                i,s,p,t,o=(r[j] for j in cols);v=(int(s),position(p),t,o)
                if i in pool and pool[i]!=v:raise ValueError('conflicting ID')
                pool[i]=v
        p=records(z,'player_pool.csv')
        names={r['Name']:r['FD_ID'] for r in p}
        if len(names)!=len(p) or len(set(names.values()))!=len(p):raise ValueError('ambiguous archived names')
        for r in p:
            if pool[r['FD_ID']][:3]!=(int(float(r['Salary'])),position(r['Position']),r['Team']):raise ValueError('archived pool mismatch')
        op=records(z,'opponent_field.csv');attrs=json.loads(z.read('opponent_field.csv.attrs.json'))
        if len(op)!=m['field_rows'] or any('weight' in k.lower() for k in op[0]):raise ValueError('unexpected field weights or length')
        keys=[tuple(names[r[s]] for s in SLOTS) for r in op];os=np.array([validate(k,pool) for k in keys])
        if not np.array_equal(os,[float(r['Salary']) for r in op]):raise ValueError('archive salary mismatch')
    info={};scores={};official={};seen=set();bad=C.Counter();actual=[];ap=[];oc=C.Counter();unique=set();maxdiff=0.;invalid_reasons=C.Counter()
    # Official player table is at the head of the standings but use a complete pass to verify count.
    with open(csvpath,encoding='utf-8-sig') as f:
        for r in csv.DictReader(f):
            if r['Contest Info']:info[r['Contest Info']]=r['Contest Value']
            if r['Player']:
                i=re.search(r'\((\d+-\d+)\)$',r['Player']).group(1)
                if i in pool and (float(r['Salary']),position(r['Roster Position']))!=pool[i][:2]:raise ValueError(f'official salary or position mismatch {i} {r["Salary"]} {r["Roster Position"]} {pool.get(i)}')
                val=float(r['FPTS']);own=float(r['%Drafted'].strip('%'))
                if i in scores and (scores[i],official[i])!=(val,own):raise ValueError('official conflict')
                scores[i]=val;official[i]=own
    lock=dt.datetime.strptime(info['Start Time'],'%Y-%m-%d %H:%M:%S ET').replace(tzinfo=ZoneInfo('America/New_York'))
    capture=dt.datetime.fromisoformat(m['captured_at_utc'])
    if capture>=lock:raise ValueError('post lock')
    with open(csvpath,encoding='utf-8-sig') as f:
        for r in csv.DictReader(f):
            eid=r['EntryId']
            if not eid:raise ValueError('blank ID')
            if eid in seen:raise ValueError('duplicate entry ID')
            seen.add(eid)
            if not r['Lineup']:bad['blank']+=1;continue
            try:
                k,s=parse(r['Lineup'],pool)
                pts=float(r['Points']);calc=sum(scores[i] for i in k)
            except (KeyError,ValueError) as e:
                bad['invalid']+=1;invalid_reasons[str(e)]+=1;continue
            maxdiff=max(maxdiff,abs(pts-calc));actual.append(s);ap.append(pts);oc.update(k);unique.add(canon(k))
    submitted=len(seen)-bad['blank'];coverage=len(actual)/submitted
    if len(seen)!=int(info['Seats Filled']) or coverage<.98 or maxdiff>.011:raise ValueError(f'{cid} coverage={coverage} count={len(seen)} score_diff={maxdiff} invalid={invalid_reasons.most_common(3)}')
    # Do not invent an actual score for undrafted players absent from the official table.
    missing={i for k in keys for i in k if i not in scores}
    oppts=np.array([sum(scores[i] for i in k) if all(i in scores for i in k) else np.nan for k in keys])
    groups=[group(k,pool) for k in keys]
    owncheck=np.mean([abs(oc[i]*100/len(actual)-v) for i,v in official.items()])
    if owncheck>.1:raise ValueError(f'official ownership disagreement {owncheck}')
    actual=np.array(actual);ap=np.array(ap)
    print(f'{cid}: {len(actual)}/{submitted} valid; {time.perf_counter()-start:.1f}s',flush=True,file=__import__('sys').stderr)
    return dict(cid=cid,lock=lock,capture=capture,slate=info['Slate'],coverage=coverage,actual=actual,ap=ap,actualown=oc,actualdup=1-len(unique)/len(actual),keys=keys,os=os,oppts=oppts,groups=groups,pool=pool,official_mae=float(owncheck),bad=dict(bad),missing_score_ids=len(missing),score_coverage=float(np.isfinite(oppts).mean()),max_score_diff=maxdiff,attrs=attrs,game_count=len({tuple(sorted((v[2],v[3]))) for v in pool.values()}),runtime=time.perf_counter()-start,submitted=submitted,archive_sha256=hashlib.file_digest(open(zippath,'rb'),'sha256').hexdigest(),standings_sha256=hashlib.file_digest(open(csvpath,'rb'),'sha256').hexdigest())
def distribution(s):
    u=CAP-s
    return dict(mean=float(u.mean()),median=float(np.median(u)),quantiles=np.quantile(u,[.1,.9,.99,.999]).tolist(),hist=hist(s).tolist(),tail_gt_1000=float(np.mean(u>1000)),tail_ge_5000=float(np.mean(u>=5000)))
def metrics(d,ix):
    s=d['os'][ix];p=d['oppts'][ix];keys=[d['keys'][i] for i in ix];n=len(keys)
    oc=C.Counter(i for k in keys for i in k);errors={i:oc[i]*100/n-d['actualown'][i]*100/len(d['actual']) for i in d['pool']}
    by={r:[v for i,v in errors.items() if d['pool'][i][1]==r] for r in ('QB','RB','WR','TE','D')}
    return dict(unused=distribution(s),salary_w1=float(wasserstein_distance(s,d['actual'])),ownership_mae_pp=float(np.mean(np.abs(list(errors.values())))),ownership_sum=sum(oc.values())*100/n,position_errors={r:dict(mae=float(np.mean(np.abs(e))),bias=float(np.mean(e))) for r,e in by.items() if e},duplicate_excess=1-len(set(map(canon,keys)))/n,score_coverage=float(np.isfinite(p).mean()),score_mean_error=float(p.mean()-d['ap'].mean()) if np.isfinite(p).all() else None,score_quantile_errors=(np.quantile(p,[.9,.99,.999])-np.quantile(d['ap'],[.9,.99,.999])).tolist() if np.isfinite(p).all() else None)
def experiment(training,d):
    if not training or any(t['lock'].date()>=d['lock'].date() or t['cid']==d['cid'] or t['slate']!=d['slate'] for t in training):raise ValueError('chronological same slate class required')
    target=np.mean([hist(t['actual']) for t in training],axis=0)
    base,_=resample(d['os'],d['groups'],target,mix=0.);chal,missing=resample(d['os'],d['groups'],target)
    assert np.array_equal(np.sort(base),np.arange(len(base)))
    assert C.Counter(d['groups'][i] for i in chal)==C.Counter(d['groups'])
    return dict(test=d['cid'],training=[t['cid'] for t in training],actual_unused=distribution(d['actual']),actual_duplicate_excess=d['actualdup'],baseline=metrics(d,base),challenger=metrics(d,chal),unsupported_target_mass=missing,group_counts_preserved=True,groups=len(set(d['groups'])),classification='TUNING chronological diagnostic, archived field resampling only')
if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--pair',nargs=2,action='append',required=True);a=parser.parse_args();start=time.perf_counter()
    ds=sorted([load(*p) for p in a.pair],key=lambda d:d['lock']);inputs=[];results=[]
    for i,d in enumerate(ds):
        inputs.append({**{k:d[k] for k in ('cid','slate','coverage','submitted','bad','official_mae','max_score_diff','missing_score_ids','score_coverage','game_count','attrs','runtime','archive_sha256','standings_sha256')},'capture':d['capture'].isoformat(),'lock':d['lock'].isoformat(),'actual_unused':distribution(d['actual']),'archived_baseline':metrics(d,np.arange(len(d['keys'])))})
        train=[t for t in ds[:i] if t['slate']==d['slate'] and t['lock'].date()<d['lock'].date()]
        if train:results.append(experiment(train,d))
    print(json.dumps(dict(version=1,seed=1729,mix=.8,bins=BINS.tolist(),inputs=inputs,results=results,runtime_seconds=time.perf_counter()-start),indent=2))
