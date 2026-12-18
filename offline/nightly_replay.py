"""Isolated recurring archive replay hook. No network, production writes, or promotion.

Runs verified TUNING only. Unregistered and HOLDOUT contests never have their
contents opened. The conservative group is sport + slate date across platforms.
Resume by full input SHA256 and replay implementation fingerprint. A failed
input is retried only if its bytes or implementation change (or --retry).
"""
import argparse,csv,datetime as dt,hashlib,json,os,pathlib,sys,tempfile,time
from collections import Counter
from player_outcome_audit import discover,audit
from nfl_projection_ablation import run as nfl_replay
from nba_projection_ablation import run as nba_replay
SOURCES=('nightly_replay.py','player_outcome_audit.py','fd_salary_challenger.py','nfl_projection_ablation.py','nba_projection_ablation.py')
SCHEMA=1
def digest(path):
    with open(path,'rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def fingerprint():
    return hashlib.sha256(''.join(digest(pathlib.Path(__file__).with_name(n)) for n in SOURCES).encode()).hexdigest()
def registry(path):
    rows={}
    with open(path,newline='') as f:
        for r in csv.DictReader(f):
            if r['split'] not in ('TUNING','HOLDOUT'):raise ValueError('unknown split')
            key=(r['sport'],r['contest_id'])
            if key in rows and rows[key]!=r:raise ValueError('conflicting registry row')
            dt.datetime.strptime(r['date_utc'],'%Y%m%d')
            rows[key]=r
    return rows
def group(r):return r['sport'],r['date_utc']
def permitted(rows,sport,cid):
    r=rows.get((sport,cid))
    if not r:return 'UNREGISTERED'
    if r['split']!='TUNING':return 'HOLDOUT'
    if any(x['split']=='HOLDOUT' and group(x)==group(r) for x in rows.values()):return 'GROUP_CONFLICT'
    return 'TUNING'
def atomic(path,record):
    path=pathlib.Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w',dir=path.parent,delete=False) as f:
        json.dump(record,f,sort_keys=True,indent=2,allow_nan=False)
        f.flush();os.fsync(f.fileno());temp=f.name
    os.replace(temp,path)
def load(path):
    if not pathlib.Path(path).exists():return {'schema':SCHEMA,'records':{}}
    data=json.loads(pathlib.Path(path).read_text())
    if data.get('schema')!=SCHEMA or not isinstance(data.get('records'),dict):raise ValueError('invalid checkpoint schema')
    return data
def choose_record(archives,standings,r,sport):
    """Try the known archive versions only after classification; actual values are TUNING."""
    errors=[]
    for _,path,site,fmt in archives:
        try:
            rr=audit(path,standings[0],sport,site,fmt)
            if rr['contest']!=r['contest_id'] or site!=({'FD':'FanDuel','DK':'DraftKings'}[r['platform']]):raise ValueError('registry identity mismatch')
            if rr['date'].replace('-','')!=r['date_utc']:raise ValueError('registry date mismatch')
            if sport=='NFL' and rr['format']!=r['format']:raise ValueError('registry format mismatch')
            return rr,path,standings[0]
        except Exception as exc:errors.append(str(exc)[:300])
    raise ValueError('; '.join(errors))
def run_nightly(roots,regpath,checkpoint,max_replays=4,retry=False):
    if max_replays<0:raise ValueError('negative replay limit')
    rows=registry(regpath);state=load(checkpoint);version=fingerprint()
    # Refuse to reuse a prior TUNING result after any registry reclassification.
    for key,record in state['records'].items():
        sport,cid=key.split(':',1)
        if permitted(rows,sport,cid)!='TUNING':raise ValueError('checkpoint registry classification changed: '+key)
    counts=Counter();blocked=[];started=time.perf_counter()
    candidates=[]
    for sport in ('NFL','NBA'):
        for cid,(archives,standings) in sorted(discover(roots,sport).items()):
            label=permitted(rows,sport,cid);counts[label]+=1
            if label!='TUNING':continue
            # Only now open files. All versions are part of fingerprint.
            key=sport+':'+cid
            signature=hashlib.sha256(json.dumps([version,rows[sport,cid],[(os.path.basename(a[1]),digest(a[1])) for a in archives],[(os.path.basename(s),digest(s)) for s in standings]],sort_keys=True).encode()).hexdigest()
            rec=state['records'].get(key,{})
            if rec.get('signature')!=signature or (retry and rec.get('status')=='blocked'):
                try:
                    rr,path,standing=choose_record(archives,standings,rows[sport,cid],sport)
                    rec={'signature':signature,'status':'audited','audit':rr,'archive_name':os.path.basename(path),'standings_name':os.path.basename(standing),'standings_sha256':digest(standing)}
                    counts['new_audits']+=1
                except Exception as exc:
                    rec={'signature':signature,'status':'blocked','stage':'audit','error':str(exc)[:1000]}
                    counts['new_blockers']+=1
                state['records'][key]=rec;atomic(checkpoint,state)
            else:counts['cache_hits']+=1
            if rec['status']=='audited':candidates.append((sport,key,rec,archives,standings))
            elif rec['status']=='blocked':blocked.append({'key':key,'stage':rec['stage'],'error':rec['error']})
    # Prioritize NFL, then date, and keep each exact replay independently atomic.
    candidates.sort(key=lambda j:(j[0]!='NFL',j[2]['audit']['date'],j[1]))
    for sport,key,rec,archives,standings in candidates[:max_replays]:
        try:
            path=next(a[1] for a in archives if os.path.basename(a[1])==rec['archive_name'] and digest(a[1])==rec['audit']['archive_sha256'])
            standing=next(s for s in standings if os.path.basename(s)==rec['standings_name'] and digest(s)==rec['standings_sha256'])
            result=nfl_replay((rec['audit'],path,standing)) if sport=='NFL' else nba_replay(rec['audit'],path,standing)
            if not result.get('exact_A') or result.get('max_A_error')!=0:raise ValueError('exact archived baseline not verified')
            rec.update(status='replayed',replay=result);counts['new_replays']+=1
        except Exception as exc:
            rec.update(status='blocked',stage='replay',error=str(exc)[:1000]);counts['new_blockers']+=1
            blocked.append({'key':key,'stage':'replay','error':rec['error']})
        atomic(checkpoint,state)
    results=[r for r in state['records'].values() if r['status']=='replayed']
    audit_count=sum('audit' in r for r in state['records'].values())
    report={'schema':SCHEMA,'counts':dict(counts),'audited_total':audit_count,'replayed_total':len(results),'pending_replays':sum(r['status']=='audited' for r in state['records'].values()),'blocked':blocked,'holdout_verified':0,'promotion':'BLOCKED: no independent holdout evaluation; retrospective player-score comparisons do not prove lineup ROI','scope':'TUNING archived player outcomes; no certification of finalized submitted-entry coverage, ownership or salary learning','runtime_seconds':time.perf_counter()-started}
    # Never claim calibration or profit improvement from replay alone.
    return report
def main():
    p=argparse.ArgumentParser();p.add_argument('--roots',nargs='+',required=True);p.add_argument('--registry',required=True);p.add_argument('--checkpoint',required=True);p.add_argument('--max-replays',type=int,default=4);p.add_argument('--retry',action='store_true');p.add_argument('--report',required=True);a=p.parse_args()
    if not any(pathlib.Path(r).is_dir() for r in a.roots):raise SystemExit('No archive directories available')
    report=run_nightly(a.roots,a.registry,a.checkpoint,a.max_replays,a.retry);atomic(a.report,report);print(json.dumps(report))
if __name__=='__main__':main()
