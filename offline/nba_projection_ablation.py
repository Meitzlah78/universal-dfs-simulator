"""Exact cached-seed NBA projection-anchor ablation; TUNING only."""
from player_outcome_audit import *
from nfl_projection_ablation import ROOTS,result_metrics
import pathlib,tempfile,sys
def pool_from_json(j):
    p=pd.DataFrame(j['rows'],columns=j['columns'])
    for c,d in j['dtypes'].items():
        if d!='object':p[c]=p[c].astype(d)
    p.attrs=j['attrs']
    return p
def run(rr,path,standing):
    t=time.perf_counter()
    with zipfile.ZipFile(path) as outer:
        check(outer)
        with zipfile.ZipFile(io.BytesIO(outer.read('original_build.zip'))) if 'original_build.zip' in outer.namelist() else zipfile.ZipFile(path) as z:
            check(z)
            p=pool_from_json(json.loads(z.read('inputs/player_pool.json')))
            meta=json.loads(z.read('inputs/engine.json'));markets=json.loads(z.read('inputs/markets.json'))
            diag=json.loads(z.read('solver/diagnostics.json'));seeds=diag['simulation_seeds'];n=diag['simulations_per_set']
            a=np.load(io.BytesIO(z.read('solver/arrays.npz')),allow_pickle=False)
            scores,info,_=read_official(standing,rr['site']);lock,_=locktime(p,info,'NBA',rr['site'])
            if dt.datetime.fromisoformat(rr['capture'])>=lock:raise ValueError('post lock')
            keys=p['Player ID'].astype(str) if rr['site']=='FanDuel' else [norm(x) for x in p.Name]
            y=np.array([scores.get(k,np.nan) for k in keys]);proj=p.Projection.to_numpy(float);valid=np.isfinite(y)&np.isfinite(proj)&(proj>0)
            if valid.sum()!=rr['positive_projection_matches']:raise ValueError('match count mismatch')
            with tempfile.TemporaryDirectory() as tmp:
                for name in z.namelist():
                    if re.fullmatch(r'implementation/[\w]+\.py',name):pathlib.Path(tmp,os.path.basename(name)).write_bytes(z.read(name))
                for name in list(sys.modules):
                    if name.startswith('simmah_'):del sys.modules[name]
                sys.path.insert(0,tmp)
                try:
                    import simmah_nba_pregame as pg
                    from simmah_nba_engine import EventRates
                    def replay():
                        engine=pg.PregameEngine(p,markets,EventRates(**meta['rates']),max_overtimes=meta['max_overtimes'],platform=rr['site'],parallel=False)
                        # Archived prepared profiles are fitted on construction seed, reused for evaluation.
                        construction=engine(n,seeds['construction'])
                        evaluation=engine(n,seeds['evaluation'])
                        return construction,evaluation
                    c,x=replay()
                    err=max(float(np.max(abs(c-a['outcomes_seed_'+str(seeds['construction'])]))),float(np.max(abs(x-a['outcomes_seed_'+str(seeds['evaluation'])]))))
                    if err!=0:raise ValueError(f'exact baseline mismatch {err}')
                    A=result_metrics(x[:,valid],y[valid],proj[valid],p.Position.to_numpy()[valid])
                    # Do not change active rotations or provider minute estimates.
                    def no_anchor(rotation,profiles,rates,*args,**kwargs):return profiles,rates,{'status':'historical roles; player means not anchored'}
                    pg.fit_player_means=no_anchor
                    _,b=replay()
                    B=result_metrics(b[:,valid],y[valid],proj[valid],p.Position.to_numpy()[valid])
                    return dict(contest=rr['contest'],archive_sha256=rr['archive_sha256'],date=rr['date'],site=rr['site'],draws=n,seeds=seeds,exact_A=True,max_A_error=err,A=A,B=B,runtime=time.perf_counter()-t,classification='TUNING; provider minutes and projection-based active eligibility retained')
                finally:sys.path.remove(tmp)
def run_job(job):
    rr,path,standing=job
    try:r=run(rr,path,standing)
    except Exception as e:r=dict(contest=rr['contest'],error=type(e).__name__+': '+str(e))
    out=pathlib.Path('offline/nba_projection_ablation_'+rr['contest']+'.json')
    temp=out.with_suffix('.tmp');temp.write_text(json.dumps(r,indent=2,allow_nan=False));temp.replace(out)
    return r
def main():
    import concurrent.futures as cf
    parser=argparse.ArgumentParser();parser.add_argument('--contest',default='197196488');parser.add_argument('--all',action='store_true');parser.add_argument('--workers',type=int,default=4);args=parser.parse_args()
    pairs=discover(ROOTS,'NBA');jobs=[]
    for rr in json.load(open('offline/nba_outcome_results.json'))['results']:
        if not args.all and rr['contest']!=args.contest:continue
        if args.all and pathlib.Path('offline/nba_projection_ablation_'+rr['contest']+'.json').exists():continue
        path=next(p for _,p,_,_ in pairs[rr['contest']][0] if hashlib.file_digest(open(p,'rb'),'sha256').hexdigest()==rr['archive_sha256'])
        jobs.append((rr,path,pairs[rr['contest']][1][0]))
    with cf.ProcessPoolExecutor(max_workers=args.workers) as ex:
        for f in cf.as_completed([ex.submit(run_job,j) for j in jobs]):
            r=f.result();print(r['contest'],r.get('error',[r.get(k,{}).get('crps') for k in ('A','B')]),flush=True)
if __name__=='__main__':main()
