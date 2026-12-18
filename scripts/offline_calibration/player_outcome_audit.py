"""Offline archived player score calibration, NFL first then NBA.
Matched standings player table only; no inference of zero on absent official rows.
All inspected slates TUNING. No production edits or independent-holdout claims.
"""
import argparse,collections as C,csv,datetime as dt,glob,hashlib,io,json,os,re,time,zipfile
from zoneinfo import ZoneInfo
import numpy as np
import pandas as pd
from fd_salary_challenger import check
ET=ZoneInfo('America/New_York')
def norm(s):return ' '.join(str(s).strip().casefold().split())
def read_official(path,site):
    z=zipfile.ZipFile(path) if path.endswith('.zip') else None
    f=io.TextIOWrapper(z.open(next(n for n in z.namelist() if n.endswith('.csv'))),encoding='utf-8-sig') if z else open(path,encoding='utf-8-sig')
    scores={};conflicts=set();info={}
    with f:
        for r in csv.DictReader(f):
            if r.get('Contest Info'):info[r['Contest Info']]=r['Contest Value']
            player=r.get('Player','')
            if not player:
                if scores:break
                continue
            role=r['Roster Position'];v=float(r['FPTS'])/(1.5 if role in ('CPT','MVP') else 1.)
            if site=='FanDuel':
                m=re.search(r'\((\d+-\d+)\)\s*$',player)
                if not m:raise ValueError('FD player ID missing')
                key=m[1]
            else:key=norm(player)
            if key in scores and abs(scores[key]-v)>.015:conflicts.add(key)
            scores[key]=v
    if z:z.close()
    for k in conflicts:scores.pop(k,None)
    return scores,info,len(conflicts)
def locktime(p,info,sport,site):
    if info.get('Start Time'):
        return dt.datetime.strptime(info['Start Time'],'%Y-%m-%d %H:%M:%S ET').replace(tzinfo=ET),'official standings contest lock'
    if sport=='NFL' and 'Game Info' in p:
        vals=[]
        for s in p['Game Info'].dropna().unique():
            m=re.search(r'(\d{1,2}/\d{1,2}/\d{4} \d{1,2}:\d{2}(?:AM|PM)) ET',s)
            if m:vals.append(dt.datetime.strptime(m[1],'%m/%d/%Y %I:%M%p').replace(tzinfo=ET))
        if len(vals):return min(vals),'archived salary slate Game Info'
    col='Weather Kickoff' if sport=='NFL' else 'Game Start'
    if col not in p:raise ValueError('lock timestamp unavailable')
    t=pd.to_datetime(p[col],errors='coerce').dropna()
    if not len(t):raise ValueError('lock timestamp unavailable')
    if t.dt.tz is None:
        if sport=='NFL':raise ValueError('NFL lock missing timezone')
        return t.min().to_pydatetime().replace(tzinfo=ET),'archived NBA Game Start interpreted ET'
    return t.min().to_pydatetime(),'archived kickoff'
def score_rows(x,y,proj,pos):
    s=np.sort(x,axis=0);n=len(s);mu=x.mean(axis=0);sd=x.std(axis=0)
    e=mu-y;pe=proj-y
    # Exact empirical CRPS = E|X-y| - .5 E|X-X'|, O(n log n).
    crps=np.mean(np.abs(s-y),axis=0)-(np.arange(1,n+1)*2-n-1)@s/n**2
    q=np.quantile(s,[.05,.10,.25,.75,.90,.95],axis=0)
    out=dict(n=len(y),sim_mae=float(np.mean(abs(e))),projection_mae=float(np.mean(abs(pe))),sim_rmse=float(np.sqrt(np.mean(e**2))),projection_rmse=float(np.sqrt(np.mean(pe**2))),sim_bias=float(e.mean()),projection_bias=float(pe.mean()),anchor_mae=float(np.mean(abs(mu-proj))),crps=float(crps.mean()),coverage50=float(np.mean((y>=q[2])&(y<=q[3]))),coverage80=float(np.mean((y>=q[1])&(y<=q[4]))),coverage90=float(np.mean((y>=q[0])&(y<=q[5]))),above_p95=float(np.mean(y>q[5])),below_p05=float(np.mean(y<q[0])),sim_sd=float(sd.mean()),actual_zero_rate=float(np.mean(y==0)),sim_zero_rate=float(np.mean(x==0)),spearman=float(pd.Series(mu).corr(pd.Series(y),method='spearman')) if np.ptp(mu)>0 and np.ptp(y)>0 else None)
    return out,dict(sim=mu,sd=sd,crps=crps,lo50=q[2],hi50=q[3],lo80=q[1],hi80=q[4],lo90=q[0],hi90=q[5],zero=np.mean(x==0,axis=0))
def width_grid(x,y):
    # Diagnostic affine spread adjustment, not a production outcome generator.
    # No ranking, score or future data is used to choose a scale at this step.
    mu=x.mean(axis=0);s=np.sort(x,axis=0);n=len(x);dev=s-mu
    pair=(np.arange(1,n+1)*2-n-1)@s/n**2
    q=np.quantile(dev,[.05,.1,.9,.95],axis=0);r={}
    for scale in (.8,1.,1.15,1.3,1.5):
        r[str(scale)]=dict(crps=float(np.mean(np.mean(abs(mu+scale*dev-y),axis=0)-scale*pair)),coverage80=float(np.mean((y>=mu+scale*q[1])&(y<=mu+scale*q[2]))),coverage90=float(np.mean((y>=mu+scale*q[0])&(y<=mu+scale*q[3]))))
    return r
def nba_arrays(z,p):
    a=np.load(io.BytesIO(z.read('solver/arrays.npz')),allow_pickle=False)
    matrices=[a[k] for k in a.files if k.startswith('outcomes_seed_')]
    if not matrices or any(m.shape[1]!=len(p) for m in matrices):raise ValueError('NBA outcome matrix order/shape')
    c=pd.read_csv(z.open('candidate_lineups.csv'),dtype=str);cs=pd.read_csv(z.open('candidate_scores.csv'))
    idx={str(v):i for i,v in enumerate(p['Player ID'])}
    if len(idx)!=len(p):raise ValueError('NBA player ID ambiguous')
    ix=np.array([[idx[v] for v in row] for row in c.to_numpy()])
    expected=cs['Evaluation Mean Points'].to_numpy()
    trials=matrices+[np.concatenate(matrices[1:]),np.concatenate(matrices)]
    errors=[float(np.max(np.abs(m.mean(axis=0)[ix].sum(axis=1)-expected))) for m in trials]
    best=int(np.argmin(errors))
    if errors[best]>.06:raise ValueError(f'NBA evaluation mean/order mismatch {errors[best]:.3f}')
    return trials[best],errors[best],c,cs
def audit(path,standing,sport,site,fmt):
    start=time.perf_counter()
    with zipfile.ZipFile(path) as outer:
        om=check(outer)
        with zipfile.ZipFile(io.BytesIO(outer.read('original_build.zip'))) if 'original_build.zip' in outer.namelist() else zipfile.ZipFile(path) as z:
            m=check(z);cid=str(m['contest_id']);capture=dt.datetime.fromisoformat(m['captured_at_utc'])
            p=pd.read_csv(z.open('player_pool.csv' if sport=='NFL' else 'inputs/player_pool.csv'))
            scores,info,conflicts=read_official(standing,site)
            lock,locksource=locktime(p,info,sport,site)
            if capture>=lock:raise ValueError(f'post-lock capture {capture.isoformat()} >= {lock.isoformat()}')
            if sport=='NFL':
                a=np.load(io.BytesIO(z.read('solver/evaluation_outcomes.npz')),allow_pickle=False);x=a['values'];names=list(a['names'])
                if len(set(names))!=len(names) or p.Name.duplicated().any() or set(names)!=set(p.Name):raise ValueError('NFL outcome names/pool mismatch')
                p=p.set_index('Name').loc[names].reset_index();order_error=None
            else:x,order_error,_,_=nba_arrays(z,p)
            if x.ndim!=2 or len(p)!=x.shape[1] or not np.isfinite(x).all():raise ValueError('invalid simulation array')
            idcol='FD_ID' if sport=='NFL' and site=='FanDuel' else 'Player ID'
            keys=[str(v) for v in p[idcol]] if site=='FanDuel' else [norm(v) for v in p.Name]
            if len(set(keys))!=len(keys):raise ValueError('ambiguous official join key')
            proj=pd.to_numeric(p.Projection,errors='coerce').to_numpy()
            y=np.array([scores.get(k,np.nan) for k in keys]);valid=np.isfinite(y)&np.isfinite(proj)
            if valid.sum()<5:raise ValueError('insufficient official player matches')
            # Primary population: pre-lock projection >0; all matched reported separately.
            primary=valid&(proj>0)
            if not primary.any():raise ValueError('no positive-projection matches')
            pos=p.Position.astype(str).to_numpy()
            metrics,detail=score_rows(x[:,primary],y[primary],proj[primary],pos[primary])
            bypos={r:score_rows(x[:,primary&(pos==r)],y[primary&(pos==r)],proj[primary&(pos==r)],pos[primary&(pos==r)])[0] for r in sorted(set(pos[primary])) if np.sum(primary&(pos==r))>=2}
            # Score well-projected players separately; avoid domination by inactive/low minutes.
            high=valid&(proj>= (15 if sport=='NBA' else 5))
            highmetrics=score_rows(x[:,high],y[high],proj[high],pos[high])[0] if high.any() else None
            allmetrics,_=score_rows(x[:,valid],y[valid],proj[valid],pos[valid])
            return dict(contest=cid,sport=sport,site=site,format=fmt,date=lock.astimezone(ET).date().isoformat(),capture=capture.isoformat(),lock=lock.isoformat(),lock_source=locksource,draws=len(x),pool=len(p),official_matches=int(valid.sum()),positive_projection_pool=int(np.sum(proj>0)),positive_projection_matches=int(primary.sum()),official_conflicts=conflicts,order_error=order_error,metrics=metrics,width_grid=width_grid(x[:,primary],y[primary]),high_projection=highmetrics,all_matched=allmetrics,positions=bypos,archive_sha256=hashlib.file_digest(open(path,'rb'),'sha256').hexdigest(),runtime_seconds=time.perf_counter()-start)
def discover(roots,sport):
    files=[f for root in roots for f in glob.glob(root+'/*')];by=C.defaultdict(list);stand=C.defaultdict(list)
    for f in files:
        n=os.path.basename(f);m=re.match(r'Simmah_(NFL|NBA)_(FanDuel|DraftKings)_(?:(Single_Game|Full_Roster|Classic|Showdown)_)?(\d+(?:-\d+)?)_(\d{8}T\d{6}Z).*Calibration.*\.zip$',n)
        if m and m[1]==sport:by[m[4]].append((m[5],f,m[2],m[3] or 'NBA'))
        m=re.match(r'(?:contest-standings-)?(\d+(?:-\d+)?)(?:\s*\(\d+\))?\.(csv|zip)$',n)
        if m:stand[m[1]].append(f)
    return {k:(sorted(v,reverse=True),sorted(stand[k],key=os.path.getsize,reverse=True)) for k,v in by.items() if k in stand}
def main(roots,sport,out):
    pairs=discover(roots,sport);res=[];failed=[]
    for cid,(archives,standings) in sorted(pairs.items()):
        errors=[]
        for _,path,site,fmt in archives:
            try:
                r=audit(path,standings[0],sport,site,fmt);res.append(r);print(cid,site,fmt,r['positive_projection_matches'],r['metrics']['sim_mae'],flush=True,file=__import__('sys').stderr);break
            except Exception as e:errors.append(str(e))
        else:failed.append(dict(contest=cid,errors=errors));print(cid,'BLOCKED',errors[0],flush=True,file=__import__('sys').stderr)
        with open(out+'.tmp','w') as f:json.dump(dict(classification='TUNING descriptive, not independent holdouts',sport=sport,discovered=len(pairs),results=res,blocked=failed),f,indent=2,allow_nan=False)
        os.replace(out+'.tmp',out)
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--sport',choices=['NFL','NBA'],required=True);p.add_argument('--roots',nargs='+',required=True);p.add_argument('--out',required=True);a=p.parse_args();main(a.roots,a.sport,a.out)
