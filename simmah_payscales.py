"""Reusable, explicitly selected NFL payout ladders; no lineup generation changes."""
import json
import math
import re
from pathlib import Path
from simmah_slate_workspaces import workspace_button, workspace_download_button, workspace_file_uploader


def payscale_name(value):
    """Payout templates describe contest structure, not a specific matchup."""
    name=re.sub(r'\s*\([A-Z]{2,4}\s*(?:@|vs\.?)\s*[A-Z]{2,4}\)\s*$', '', str(value), flags=re.I)
    name=re.sub(r'^\s*[A-Z]{2,4}\s*(?:@|vs\.?)\s*[A-Z]{2,4}\s*[—–-]\s*', 'NFL Showdown — ', name, flags=re.I)
    return re.sub(r'\s*\(Oct \d+\)\s*$', '', name).strip()


def validate_tiers(tiers):
    result=[]; last=0; previous=float('inf')
    for first,end,prize in tiers:
        first_n,end_n=float(first),float(end); prize=float(prize)
        if not all(math.isfinite(v) for v in (first_n,end_n,prize)) or first_n!=int(first_n) or end_n!=int(end_n):
            raise ValueError('Ranks must be whole numbers and prizes must be finite.')
        first,end=int(first_n),int(end_n)
        if first!=last+1 or end<first or prize<0 or prize>previous:
            raise ValueError('Tiers must cover consecutive ranks from 1, without overlaps, and prizes must not increase.')
        result.append([first,end,prize]);last=end;previous=prize
    if not result or not any(row[2]>0 for row in result):raise ValueError('Enter at least one paid tier.')
    return result


def parse_tiers(text):
    rows=[]
    for line in text.splitlines():
        line=line.strip().strip('|').strip()
        if not line:continue
        match=re.fullmatch(r'(\d+)(?:st|nd|rd|th)?\s*(?:[-–—]\s*(\d+)(?:st|nd|rd|th)?)?\s*(?:\||,|\t|:)\s*\$?([\d,]+(?:\.\d+)?)',line,re.I)
        if not match:raise ValueError('Use one tier per line: 1,250 or 7-8,30 (no headings).')
        rows.append([int(match[1]),int(match[2] or match[1]),float(match[3].replace(',',''))])
    return validate_tiers(rows)


def catalog(root):
    rows={}
    legacy=root/'dk_payout_library.json'
    if legacy.exists():
        for profile in json.loads(legacy.read_text()).get('profiles',[]):
            name=profile.get('contest_family') or profile['contest_name']
            rows['dk:'+name]={'name':name,'site':'DraftKings','payouts':validate_tiers(profile['payout_ranges'])}
    seed=root/'saved_contests_seed.json'
    if seed.exists():
        for profile in json.loads(seed.read_text()).get('contests',[]):
            if profile.get('payouts'):
                site='DraftKings' if profile['format'].startswith('DraftKings') else 'FanDuel'
                rows[site+':'+profile['name']]={'name':profile['name'],'site':site,'payouts':validate_tiers(profile['payouts'])}
    path=root/'saved_payscales.json'
    if path.exists():rows.update(json.loads(path.read_text()).get('profiles',{}))
    return rows


def render_panel(st,active,format_name):
    root=Path(__file__).resolve().parent/'data';path=root/'saved_payscales.json'
    site='DraftKings' if format_name.startswith('DraftKings') else 'FanDuel'
    key='payscale_'+format_name
    active=dict(active)
    try:profiles=catalog(root)
    except (OSError,ValueError,KeyError,TypeError) as exc:
        st.error('Saved payscales could not load: '+str(exc));return active
    profiles.update(st.session_state.get('saved_payscales',{}))
    # The live manual save used the display name as its key before the catalog deploy.
    canonical_dime = 'DraftKings:6000-nfl-dime-package-197897017'
    manual_dime = 'DraftKings:NFL $6K Dime Package [Just $0.10!]'
    if canonical_dime in profiles and manual_dime in profiles:
        if profiles[canonical_dime]['payouts'] == profiles[manual_dime]['payouts']:
            del profiles[manual_dime]
    profiles={pid:dict(p, name=payscale_name(p['name'])) for pid,p in profiles.items()}
    choices={pid:p for pid,p in profiles.items() if p['site']==site and
        (site!='DraftKings' or re.search(r'\b(?:dime package|jukebox)\b',p['name'],re.I))}
    st.write('### Saved payscales')
    # A format-wide widget carried the last contest's selection into another
    # contest. Keep the widget scoped to the uploaded contest instead.
    contest_id=str(active.get('id') or 'unselected')
    choice_key=key+'_choice_'+contest_id
    options=['']+list(choices)
    if canonical_dime in choices and manual_dime not in choices and st.session_state.get(choice_key)==manual_dime:
        st.session_state[choice_key]=canonical_dime
    exact=[]
    for pid,profile in choices.items():
        if profile['name']!=payscale_name(active.get('name','')):continue
        if profile.get('format') and profile['format']!=format_name:continue
        fee=profile.get('entry_fee');current_fee=active.get('entry_fee')
        if fee is not None and current_fee is not None and abs(float(fee)-float(current_fee))>1e-8:continue
        exact.append(pid)
    # Only an unambiguous exact name/format/fee match may initialize a new
    # selection. Explicit subsequent choices, including blank, stay in state.
    default=exact[0] if len(exact)==1 else ''
    if choice_key in st.session_state and st.session_state[choice_key] not in options:
        del st.session_state[choice_key]
    choice=st.selectbox('Payscale',options,index=options.index(default),
        format_func=lambda pid:choices[pid]['name'] if pid else 'Use current contest payouts',key=choice_key)
    # Existing single-game evaluation reads this application-state alias; it is
    # no longer itself a widget key.
    st.session_state[key+'_choice']=choice

    base_key=key+'_base_'+str(active.get('id',''))
    if not active.get('payout_profile_id'):
        st.session_state[base_key]=dict(active)
    elif not choice:
        active=dict(st.session_state.get(base_key,active))
        if format_name=='DraftKings Showdown':
            st.session_state.pop('contest_payout_schedule',None)
            st.session_state.pop('contest_payout_contest_id',None)
    if choice:
        try:
            tiers=validate_tiers(choices[choice]['payouts'])
            profile=choices[choice]
            saved_capacity=profile.get('field_size')
            current_capacity=active.get('field_size')
            initial_capacity=int(saved_capacity or current_capacity or 0)
            if initial_capacity<tiers[-1][1]:initial_capacity=None
            capacity=st.number_input('Contest field size',min_value=max(2,tiers[-1][1]),
                value=initial_capacity,step=1,
                key=key+'_capacity_'+choice+'_'+str(active.get('id','')),
                help='Total contest entries, not your entries or the simulated opponent sample. Saved exact capacities fill automatically; rounded lobby counts do not.')
            if capacity is not None:active['field_size']=int(capacity)
            st.caption(f'{tiers[-1][1]:,} paid places · ${sum((b-a+1)*p for a,b,p in tiers):,.2f} total prizes')
            if capacity is None or capacity<tiers[-1][1]:
                st.info('This payscale has '+format(tiers[-1][1],',')+' paid places. Enter the exact total contest capacity above; its original capacity was not confirmed.')
            else:
                active.update(payouts=tiers,payout_profile_id=choice,payout_profile_name=choices[choice]['name'],prize_pool=sum((b-a+1)*p for a,b,p in tiers))
                if format_name=='DraftKings Showdown' and active.get('id'):
                    from simmah_contests import payout_vector
                    st.session_state['contest_payout_schedule']=payout_vector(capacity,tiers)
                    st.session_state['contest_payout_contest_id']=str(active['id'])
                    st.session_state['contest_payout_source_name']='Selected saved payscale: '+choices[choice]['name']
                st.caption('Selected for this contest. Re-run Contest Sim to update payout results.')
        except (ValueError,TypeError) as exc:st.error(str(exc))
    with st.expander('Save a payscale',expanded=False):
        name=st.text_input('Payscale name',key=key+'_name')
        text=st.text_area('Payout tiers — one rank or range per line',key=key+'_tiers',help='Example: 1,250 followed by 2,150 and 3-5,100. No headings.')
        if workspace_button(st,'Save payscale',key=key+'_save'):
            try:
                if not name.strip():raise ValueError('Name this payscale first.')
                tiers=parse_tiers(text) if text.strip() else validate_tiers(active.get('payouts') or active.get('payout_tiers') or [])
                pid=site+':'+name.strip()
                if pid in profiles:raise ValueError('That name already exists. Use a new name to preserve the saved scale.')
                profiles[pid]={'name':payscale_name(name),'site':site,'payouts':tiers}
                persist(path,profiles)
                st.session_state['saved_payscales']=profiles
                st.success('Payscale saved. Select it above; download a backup to keep it across hosting rebuilds.')
            except (ValueError,OSError,TypeError) as exc:st.error('Could not save payscale: '+str(exc))
        upload=workspace_file_uploader(st,'Restore payscales backup',type=['json'],key=key+'_restore')
        if upload is not None and workspace_button(st,'Restore payscales',key=key+'_restore_use'):
            try:
                incoming=json.loads(upload.getvalue())['profiles']
                for pid,profile in incoming.items():
                    if profile['site'] not in {'DraftKings','FanDuel'} or not profile['name'].strip():raise ValueError('Invalid payscale metadata')
                    profile['payouts']=validate_tiers(profile['payouts'])
                profiles.update(incoming)
                persist(path,profiles)
                st.session_state['saved_payscales']=profiles
                st.rerun()
            except (ValueError,KeyError,TypeError,OSError) as exc:st.error('Could not restore payscales: '+str(exc))
        workspace_download_button(st,'Download payscales backup' ,json.dumps({'version':1,'profiles':profiles},indent=2),'Simmah_Payscales.json','application/json',key=key+'_backup')
    return active


def persist(path,profiles):
    import os,tempfile
    path.parent.mkdir(parents=True,exist_ok=True)
    fd,temp=tempfile.mkstemp(dir=path.parent,prefix='payscales-',suffix='.json')
    try:
        with os.fdopen(fd,'w') as stream:json.dump({'version':1,'profiles':profiles},stream,indent=2)
        os.replace(temp,path)
    finally:
        if os.path.exists(temp):os.unlink(temp)


def reapply_showdown(st,active):
    """Explicit selection takes priority over later automatic payout fetches."""
    choice=st.session_state.get('payscale_DraftKings Showdown_choice')
    if choice and active.get('payout_profile_id')==choice and active.get('payouts'):
        from simmah_contests import payout_vector
        st.session_state['contest_payout_schedule']=payout_vector(int(active['field_size']),active['payouts'])
        st.session_state['contest_payout_contest_id']=str(active['id'])
        st.session_state['contest_payout_source_name']='Selected saved payscale: '+active.get('payout_profile_name','Saved payscale')

