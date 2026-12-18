"""Offline FD full roster: legal same-team/position mutations of archived field,
prior-date salary and marginal ownership calibration, paired proposal seeds.
No live changes; archived final field is comparator, not regenerated production.
"""
import argparse, collections as C, csv, io, json, re, time, zipfile
import numpy as np
import pandas as pd
from fd_full_salary_challenger import BINS,CAP,SLOTS,load,hist,metrics,validate,group,canon
SEED=1729
POS=('QB','RB','WR','TE','D')
def archive(path):
    with zipfile.ZipFile(path) as z:
        raw=io.BytesIO(z.read('original_build.zip')) if 'original_build.zip' in z.namelist() else path
        with zipfile.ZipFile(raw) as b:
            p=pd.read_csv(b.open('player_pool.csv'))
            c=pd.read_csv(b.open('scored_lineups.csv'))
            outcomes=np.load(io.BytesIO(b.read('solver/evaluation_outcomes.npz')),allow_pickle=False)
            return p,c,outcomes['values'],outcomes['names']
def features(d,p):
    ids=p.FD_ID.tolist();n=len(d['keys'])
    own=C.Counter(i for k in d['keys'] for i in k)
    a=np.array([own[i]/n for i in ids])
    pos=p.Position.to_numpy(str)
    x=np.column_stack([np.ones(len(p)),np.log1p(100*a),p.Projection.to_numpy(float)/20,p.Salary.to_numpy(float)/6000,*[(pos==r).astype(float) for r in POS]])
    return x,a
def learn(train,d,p):
    if not train or any(t['lock'].date()>=d['lock'].date() or t['slate']!=d['slate'] for t,_ in train):raise ValueError('non-prior training')
    xx=[];yy=[]
    for t,q in train:
        x,a=features(t,q);actual=np.array([t['actualown'][i]/len(t['actual']) for i in q.FD_ID])
        xx.append(x);yy.append(np.clip(np.log((actual+.003)/(a+.003)),-2,2))
    x=np.concatenate(xx);y=np.concatenate(yy)
    # Regularized fixed features; equally weight each contest, no evaluation fit.
    w=np.concatenate([np.repeat(1/len(v),len(v)) for v in xx])
    coef=np.linalg.solve(x.T@(x*w[:,None])+.1*np.eye(x.shape[1]),x.T@(w*y))
    x,a=features(d,p)
    desired=np.maximum((a+.003)*np.exp(.5*np.clip(x@coef,-1.5,1.5))-.003,0)
    # Return role-coherent totals by retaining archived position totals (FLEX mix).
    for pos in POS:
        ix=p.Position.to_numpy()==pos;target=a[ix].sum()
        if not target:desired[ix]=0;continue
        v=desired[ix]+1e-9
        lo,hi=0.,max(1.,1/v.min())
        for _ in range(60):
            mid=(lo+hi)/2
            if np.minimum(1,v*mid).sum()<target:lo=mid
            else:hi=mid
        desired[ix]=np.minimum(1,v*hi)
    return desired,coef
def proposals(d,p,draws=30,seed=SEED):
    ids=p.FD_ID.tolist();idx={i:j for j,i in enumerate(ids)}
    original=np.array([[idx[i] for i in k] for k in d['keys']],int)
    sal=p.Salary.to_numpy(int);rng=np.random.default_rng(seed)
    _,a=features(d,p)
    choices={}
    for _,g in p.groupby(['Team','Position'],sort=False):
        ix=g.index.to_numpy(int);prob=(a[ix]+.002);prob=.8*prob/prob.sum()+.2/len(ix)
        for i in ix:choices[i]=(ix,prob)
    # Independently sample legal substitutions, preserving team and position of
    # every slot, thus QB stack/bring-back and team split exactly.
    out=[original];parents=[np.arange(len(original))]
    for trial in range(draws):
        k=original.copy()
        for _ in range(1+trial%3):
            slot=rng.integers(0,9,len(k));row=np.arange(len(k));old=k[row,slot]
            new=old.copy()
            for i in np.unique(old):
                mask=np.flatnonzero(old==i);ix,pr=choices[i];new[mask]=rng.choice(ix,len(mask),p=pr)
            k[row,slot]=new
        ok=(sal[k].sum(axis=1)<=CAP)&np.all(np.diff(np.sort(k,axis=1),axis=1)!=0,axis=1)&np.any(np.sort(k,axis=1)!=np.sort(original,axis=1),axis=1)
        out.append(k[ok]);parents.append(np.flatnonzero(ok))
    return np.concatenate(out),np.concatenate(parents)
def quotas(d,k,parent,p,target):
    # Joint group/salary bucket quotas, with capacity fallback explicitly reported.
    _,g=np.unique(np.array([repr(x) for x in d['groups']]),return_inverse=True)
    sal=p.Salary.to_numpy(int)[k].sum(axis=1)
    b=np.searchsorted(BINS,CAP-sal,side='right')-1
    nbin=len(target);cell=g[parent]*nbin+b
    sizes=np.bincount(cell,minlength=(g.max()+1)*nbin).reshape(-1,nbin)
    q=np.zeros_like(sizes);missing=0.
    for i,n in enumerate(np.bincount(g)):
        capacity=sizes[i];t=target*(capacity>0)
        missing+=n*(1-t.sum())/len(g)
        if not t.sum():t=capacity.astype(float)
        # Allocate only supported counts; if a bin exhausts capacity, spill
        # into nearest supported distribution instead of fabricating entries.
        raw=t/t.sum()*n
        a=np.minimum(np.floor(raw).astype(int),capacity)
        while a.sum()<n:
            avail=capacity>a
            if not avail.any():raise ValueError('capacity failure')
            priority=np.where(avail,raw-a,-np.inf);j=int(np.argmax(priority));a[j]+=1
        q[i]=a
    assert np.array_equal(q.sum(axis=1),np.bincount(g))
    return cell,q.ravel(),sal,missing,g[parent]
def inclusion(logw,cell,q):
    w=np.exp(np.clip(logw,-25,25));total=np.bincount(cell,weights=w,minlength=len(q))
    scale=np.divide(q,total,out=np.zeros(len(q)),where=total>0)
    for _ in range(35):
        p=np.minimum(1,w*scale[cell]);mass=np.bincount(cell,weights=p,minlength=len(q))
        if np.max(np.abs(mass-q))<1e-6:break
        scale*=np.divide(q,mass,out=np.ones(len(q)),where=mass>0)
    return np.minimum(1,w*scale[cell])
def select(k,cell,q,nplayers,desired=None,seed=SEED):
    logw=np.zeros(len(k));n=q.sum()
    if desired is not None:
        for _ in range(30):
            prob=inclusion(logw,cell,q)
            own=np.bincount(k.ravel(),weights=np.repeat(prob,9),minlength=nplayers)/n
            change=.2*np.clip(np.log((desired+.001)/(own+.001)),-1.5,1.5)
            logw=np.clip(logw+change[k].sum(axis=1),-20,20)
    rng=np.random.default_rng(seed);order=np.argsort(cell,kind='stable')
    edges=np.searchsorted(cell[order],np.arange(len(q)+1));u=rng.random(len(k));out=[]
    for c,nq in enumerate(q):
        if not nq:continue
        ix=order[edges[c]:edges[c+1]]
        # Identical uniforms across arms; weighted race, no proposal reused.
        rate=-np.log(np.maximum(u[ix],1e-300))/np.exp(logw[ix])
        out.extend(ix[np.argsort(rate,kind='stable')[:nq]])
    out=np.array(out)
    assert len(np.unique(out))==n and np.array_equal(np.bincount(cell[out],minlength=len(q)),q)
    return out
def official(path):
    s={}
    with open(path,encoding='utf-8-sig') as f:
        for r in csv.DictReader(f):
            if r['Player']:s[re.search(r'\((\d+-\d+)\)$',r['Player'])[1]]=float(r['FPTS'])
            elif s:break
    return s
def field_metrics(d,p,picks,score):
    keys=[tuple(p.FD_ID.iloc[k]) for k in picks]
    sal=np.array([validate(k,d['pool']) for k in keys])
    groups=[group(k,d['pool']) for k in keys]
    assert C.Counter(groups)==C.Counter(d['groups'])
    # Missing official actuals stay NaN; no fabricated zeros.
    pts=np.array([sum(score.get(i,np.nan) for i in k) for k in keys])
    return metrics(dict(d,keys=keys,os=sal,oppts=pts),np.arange(len(keys)))
def ranks(p,c,x,names,fields,scores,d):
    # Fixed first 2,000 archived pre-lock draws, identical across all arms.
    name_idx={n:i for i,n in enumerate(names)}
    pidx=np.array([name_idx[n] for n in p.Name]);cx=np.array([[name_idx[v] for v in row] for row in c[list(SLOTS)].to_numpy()])
    # Use common outcomes, avoid selecting by actual results.
    hits={name:np.zeros(len(cx)) for name in fields};draws=min(2000,len(x))
    for start in range(0,draws,64):
        v=x[start:min(draws,start+64)]
        cp=v[:,cx].sum(axis=2)
        for name,k in fields.items():
            fp=v[:,pidx[k]].sum(axis=2);cut=np.partition(fp,fp.shape[1]-100,axis=1)[:,fp.shape[1]-100]
            hits[name]+=(cp>cut[:,None]).sum(axis=0)
    name_to_id=dict(zip(p.Name,p.FD_ID))
    realized=np.array([sum(scores.get(name_to_id[n],np.nan) for n in row) for row in c[list(SLOTS)].to_numpy()])
    threshold=float(np.quantile(d['ap'],.99));res={}
    for name,h in hits.items():
        selected=np.argsort(-h,kind='stable')[:150];vals=realized[selected]
        res[name]={'known_actuals':int(np.isfinite(vals).sum()),'actual_top1_count':int(np.sum(vals>=threshold)), 'actual_mean':float(np.nanmean(vals)),'actual_best':float(np.nanmax(vals)), 'estimated_top1_mean':float(h[selected].mean()/draws)}
    return {'draws':draws,'candidate_count':len(cx),'actual_top1_threshold':threshold,'diagnostic_unconstrained_top150':res}
def run(pairs):
    ds=[];res=[]
    for csvpath,zippath in pairs:
        d=load(csvpath,zippath);p,c,x,names=archive(zippath)
        train=[(t,q) for t,q in ds if t['slate']==d['slate'] and t['lock'].date()<d['lock'].date()]
        if train:
            start=time.perf_counter();target=np.mean([hist(t['actual']) for t,_ in train],axis=0)
            target=.95*target+.05*hist(d['os'])
            desired,coef=learn(train,d,p)
            k,parent=proposals(d,p);cell,q,sal,missing,g=quotas(d,k,parent,p,target)
            ix=select(k,cell,q,len(p));jx=select(k,cell,q,len(p),desired)
            assert np.array_equal(np.sort(sal[ix]//100*0+np.searchsorted(BINS,CAP-sal[ix],side='right')),np.sort(np.searchsorted(BINS,CAP-sal[jx],side='right')))
            score=official(csvpath);base=np.array([[p.index[p.FD_ID==i][0] for i in row] for row in d['keys']])
            r=dict(test=d['cid'],training=[t['cid'] for t,_ in train],classification='TUNING; limited prior groups; not independent validation',seed=SEED,proposals=len(k),new_proposals=len(k)-len(base),prior_target_hist=target.tolist(),unsupported_mass=missing,ownership_model_coefficients=coef.tolist(),desired_ownership_sum=float(desired.sum()*100),actual_coverage=d['coverage'],capture=d['capture'].isoformat(),lock=d['lock'].isoformat(),archive_sha256=d['archive_sha256'],standings_sha256=d['standings_sha256'],baseline=metrics(d,np.arange(len(d['keys']))),salary_only=field_metrics(d,p,k[ix],score),joint=field_metrics(d,p,k[jx],score),field_runtime=time.perf_counter()-start)
            print(d['cid'],'field metrics complete',flush=True,file=__import__('sys').stderr)
            r['rank']=ranks(p,c,x,names,{'archive':base,'salary_only':k[ix],'joint':k[jx]},score,d);r['runtime']=time.perf_counter()-start
            res.append(r);print(d['cid'],'ranking complete',flush=True,file=__import__('sys').stderr)
        ds.append((d,p))
    return res
if __name__=='__main__':
    a=argparse.ArgumentParser();a.add_argument('--pair',nargs=2,action='append',required=True);args=a.parse_args()
    print(json.dumps({'results':run(args.pair)},indent=2,allow_nan=False))
