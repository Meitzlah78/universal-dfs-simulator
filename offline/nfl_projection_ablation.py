"""TUNING only: replay archived NFL engine, then remove projection dependencies.
Run with OPENBLAS_NUM_THREADS=1 python offline/nfl_projection_ablation.py.
Historical player eligibility remains archived (possibly projection-filtered).
"""
import concurrent.futures as cf
import inspect,sys,tempfile,pathlib
from player_outcome_audit import *
ROOTS=['outcomehistory','fullhistory','history','upload']
METRICS=('sim_mae','sim_rmse','sim_bias','crps','coverage90','anchor_mae')
def history_engine(source):
    start=source.index('        def weights(group, field, history_weight):')
    end=source.index('        rec_w = weights(',start)
    replacement="""        def weights(group, field, history_weight):
            history = np.array([max(roles.get(str(r['Name']), {}).get(field, 0), 0) for r in group], dtype=float)
            if not len(history):
                return history
            return history / history.sum() if history.sum() else np.ones(len(history))/len(history)
"""
    source=source[:start]+replacement+source[end:]
    old="return str(max(options, key=lambda r: float(r.get('Projection', 0)))['Name']) if options else None"
    assert source.count(old)==1
    source=source.replace(old,"return str(options[0]['Name']) if options else None")
    old="projected_qbs=[r for r in players if position(r)=='QB' and float(r.get('Projection',0))>0]"
    assert source.count(old)==1
    source=source.replace(old,"projected_qbs=[r for r in players if position(r)=='QB']")
    assert 'Projection' not in source
    return source
def kw(fn,**kwargs):
    return {k:v for k,v in kwargs.items() if k in inspect.signature(fn).parameters}
def result_metrics(x,y,proj,pos):
    overall=score_rows(x,y,proj,pos)[0]
    return {**{k:overall[k] for k in METRICS},'n':len(y),'positions':{r:{k:v for k,v in score_rows(x[:,pos==r],y[pos==r],proj[pos==r],pos[pos==r])[0].items() if k in METRICS or k=='n'} for r in sorted(set(pos)) if sum(pos==r)>=2}}
def run(job):
    rr,path,standing=job
    t=time.perf_counter()
    with zipfile.ZipFile(path) as outer:
        check(outer)
        with zipfile.ZipFile(io.BytesIO(outer.read('original_build.zip'))) if 'original_build.zip' in outer.namelist() else zipfile.ZipFile(path) as z:
            check(z)
            m=json.loads(z.read('solver/cache/prepared/manifest.json'));spec=m['spec'];fit=m['fit_spec']
            payload=json.loads(z.read('solver/cache/fit/'+spec['fit_key']+'.json'))['payload']
            gain=payload.get('market_gain',{r['Team']:r['Event efficiency'] for r in m['market_report']})
            p=pd.DataFrame(fit['players']);roles=fit['roles'];platform=fit['platform']
            if p.Name.duplicated().any() or p.Projection.le(0).any():raise ValueError('ineligible or duplicate pool')
            pool=pd.read_csv(z.open('player_pool.csv')).set_index('Name').loc[p.Name]
            scores,info,_=read_official(standing,rr['site'])
            lock,_=locktime(pool.reset_index(),info,'NFL',rr['site'])
            if dt.datetime.fromisoformat(rr['capture'])>=lock:raise ValueError('post lock')
            keys=pool.FD_ID.astype(str) if platform=='FanDuel' else [norm(n) for n in p.Name]
            y=np.array([scores.get(k,np.nan) for k in keys]);valid=np.isfinite(y)
            if valid.sum()!=rr['positive_projection_matches']:raise ValueError('official match count mismatch')
            proj=p.Projection.to_numpy()[valid];pos=p.Position.to_numpy()[valid]
            a=np.load(io.BytesIO(z.read('solver/cache/prepared/outcomes.npz')),allow_pickle=False)
            if list(a['names'])!=list(p.Name):raise ValueError('prepared name order mismatch')
            official=np.load(io.BytesIO(z.read('solver/evaluation_outcomes.npz')),allow_pickle=False)
            if list(official['names'])!=list(p.Name) or not np.array_equal(a['evaluation'],official['values']):raise ValueError('prepared vs evaluation archive mismatch')
            expected=a['evaluation']
            with tempfile.TemporaryDirectory() as tmp:
                for n in z.namelist():
                    if re.fullmatch(r'implementation/[\w]+\.py',n):
                        pathlib.Path(tmp,os.path.basename(n)).write_bytes(z.read(n))
                # Worker process may handle multiple tasks: block cross-archive module reuse.
                for name in list(sys.modules):
                    if name.startswith('simmah_'):del sys.modules[name]
                sys.path.insert(0,tmp)
                try:
                    import simmah_nfl_engine as engine
                    from simmah_nfl_scoring import score_nfl_stat_line
                    from simmah_market_calibration import calibrate_market_inputs
                    def simulate(frame,params,market):
                        fn=engine.simulate_stat_lines
                        stats=fn(frame,roles,np.random.default_rng(spec['evaluation_seed']),spec['count'],spec['correlation_strength'],**kw(fn,weather_by_team=spec['weather'],projection_inputs=params,scoring_platform=platform,market_gain=market,learned_parameters=fit.get('learned_parameters')))
                        return np.column_stack([np.asarray(score_nfl_stat_line(dict(stats[r.Name],is_defense=int(r.Position.upper().split('/')[0] in {'D','DEF','DST'})),platform),float) for r in frame.itertuples()])
                    start=time.perf_counter()
                    base=simulate(p,payload['parameters'],gain)
                    exact=bool(np.array_equal(base,expected));error=float(np.max(abs(base-expected)))
                    if not exact:raise ValueError(f'archived exact A failed max error {error}')
                    A=result_metrics(base[:,valid],y[valid],proj,pos)
                    runtime_a=time.perf_counter()-start
                    start=time.perf_counter()
                    nofit=simulate(p,{},gain)
                    B=result_metrics(nofit[:,valid],y[valid],proj,pos)
                    runtime_b=time.perf_counter()-start
                    # Reject ambiguous starter/role selection instead of choosing by projection.
                    for team,g in p.groupby('Team'):
                        for positions in ({'QB'},{'K'},{'D','DEF','DST'}):
                            if g.Position.str.upper().str.split('/').str[0].isin(positions).sum()>1:raise ValueError('ambiguous QB/K/DST '+team)
                    source=pathlib.Path(engine.__file__).read_text()
                    exec(compile(history_engine(source),engine.__file__,'exec'),engine.__dict__)
                    frame=p.drop(columns='Projection')
                    start=time.perf_counter()
                    newgain,_=calibrate_market_inputs(frame,roles,{},spec['weather'],platform,spec['market_targets'],**kw(calibrate_market_inputs,pilot_n=max(512,int(fit['pilot_n'])),learned_parameters=fit.get('learned_parameters'),correlation_strength=spec['correlation_strength']))
                    independent=simulate(frame,{},newgain)
                    C=result_metrics(independent[:,valid],y[valid],proj,pos)
                    return dict(contest=rr['contest'],date=rr['date'],site=rr['site'],format=rr['format'],archive_sha256=rr['archive_sha256'],draws=spec['count'],seed=spec['evaluation_seed'],exact_A=exact,max_A_error=error,A=A,B=B,C=C,runtime_A=runtime_a,runtime_B=runtime_b,runtime_C=time.perf_counter()-start,runtime_total=time.perf_counter()-t)
                finally:sys.path.remove(tmp)
def safe(job):
    try:return run(job)
    except Exception as e:return dict(contest=job[0]['contest'],error=type(e).__name__+': '+str(e))
def main():
    args=argparse.ArgumentParser();args.add_argument('--workers',type=int,default=4);args.add_argument('--limit',type=int);args.add_argument('--out',default='offline/nfl_projection_ablation_results.json');a=args.parse_args()
    pairs=discover(ROOTS,'NFL');jobs=[]
    for r in json.load(open('offline/nfl_outcome_results.json'))['results']:
        for _,path,_,_ in pairs[r['contest']][0]:
            if hashlib.file_digest(open(path,'rb'),'sha256').hexdigest()==r['archive_sha256']:
                jobs.append((r,path,pairs[r['contest']][1][0]));break
    jobs.sort(key=lambda j:(j[0]['format'] in ('Classic','Full_Roster'),j[0]['date']))
    if a.limit:jobs=jobs[:a.limit]
    out=pathlib.Path(a.out);done=json.loads(out.read_text())['results'] if out.exists() else []
    jobs=[j for j in jobs if j[0]['contest'] not in {d['contest'] for d in done}]
    with cf.ProcessPoolExecutor(max_workers=a.workers) as ex:
        for f in cf.as_completed([ex.submit(safe,j) for j in jobs]):
            r=f.result();done.append(r);print(r['contest'],r.get('error',[r.get(k,{}).get('crps') for k in ('A','B','C')]),flush=True)
            tmp=out.with_suffix('.tmp');tmp.write_text(json.dumps(dict(classification='TUNING only; archived pre-lock eligibility retained',A='exact archived',B='remove fitted player multipliers, retain projection shares and archived market gains',C='historical opportunity shares, no player projection column, refit market gains',results=done),indent=2,allow_nan=False));tmp.replace(out)
if __name__=='__main__':main()
