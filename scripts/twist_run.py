import json, sys, time
sys.path.insert(0,'/downloads/twist-bot-repo')
import twist_helper as th
th.CONNECT_TIMEOUT=20; th.READ_TIMEOUT=50
STATE=sys.argv[1]; MODE=sys.argv[2]
st=json.load(open(STATE))
proxies=['http://196.204.80.108:1976','http://41.33.203.115:1981','http://41.33.173.82:8080']
PROG=STATE.replace('.json','_prog.json')
try: prog=json.load(open(PROG))
except Exception: prog={'posted':{}}
def api(prox):
    a=th.TwistMusicAPI(); a.session.proxies.update({'http':prox,'https':prox}); a.apply_session(st); return a
def call(fn,label,attempts=4):
    for i in range(attempts):
        for prox in proxies:
            try:
                out=fn(api(prox)); print('%s OK via %s'%(label,prox),flush=True); return out
            except th.ApiError as e:
                if e.kind!=th.ApiError.NETWORK: print('%s err %s %s'%(label,e.status,e.message[:120]),flush=True); return None
    print('%s UNREACHABLE'%label, flush=True); return None
start=time.time(); BUDGET=95
if MODE=='balance':
    b=call(lambda a:a.get_balance(),'BALANCE'); print('BALANCE =',b,flush=True)
elif MODE=='tasks':
    tasks=call(lambda a:a.get_tasks(),'TASKS')
    if tasks:
        op=[t for t in tasks if not th.TwistMusicAPI.task_done(t)]
        print('TOTAL %d OPEN %d'%(len(tasks),len(op)),flush=True)
        for t in op: print('  ', th.first_value(t,th.TASK_ID_KEYS),'|',th.first_value(t,th.TASK_TITLE_KEYS),'| +',th.TwistMusicAPI.task_reward(t),flush=True)
elif MODE=='collect':
    tasks=call(lambda a:a.get_tasks(),'TASKS')
    if tasks:
        ids=[th.first_value(t,th.TASK_ID_KEYS) for t in tasks if not th.TwistMusicAPI.task_done(t)]
        for tid in ids:
            if tid in prog['posted']: continue
            if time.time()-start>BUDGET: break
            done=False
            for attempt in range(2):
                for prox in proxies:
                    try:
                        a=api(prox)
                        r=a.post_action((th.PATH_TASK_ACTION.format(task_id=tid),th.PATH_TASK_ACTION_ALT.format(task_id=tid)),'action')
                        prog['posted'][tid]=r.status_code
                        print('%s -> %s'%(tid,r.status_code),flush=True); done=True; break
                    except th.ApiError as e:
                        if e.kind!=th.ApiError.NETWORK:
                            prog['posted'][tid]='ERR%s'%e.status; print('%s -> ERR %s'%(tid,e.status),flush=True); done=True; break
                if done: break
            json.dump(prog,open(PROG,'w'))
    print('POSTED', len(prog['posted']), flush=True)
elif MODE=='packages':
    pk=call(lambda a:a.get_packages(),'PACKAGES')
    if pk: print('PACKAGES', json.dumps([{'id':p['id'],'units':p['units'],'cost':p['cost']} for p in pk], ensure_ascii=False), flush=True)
elif MODE=='history':
    items=call(lambda a:a.get_history(),'HISTORY')
    if items:
        for i in items[:8]: print(json.dumps(i, ensure_ascii=False)[:200], flush=True)
elif MODE=='redeem':
    pkg_id=sys.argv[3]; cost=int(sys.argv[4]); units=int(sys.argv[5])
    b0=call(lambda a:a.get_balance(),'BAL_BEFORE'); print('BAL_BEFORE',b0,flush=True)
    res=None
    for prox in proxies:
        try:
            a=api(prox); r=a.redeem({'id':pkg_id,'units':units,'cost':cost,'name':'%d وحدة اتصالات'%units})
            print('REDEEM via %s -> %s'%(prox,json.dumps(r,ensure_ascii=False)),flush=True); res=r; break
        except th.ApiError as e:
            print('REDEEM exc via %s: %s'%(prox,e.message[:100]),flush=True); res={'ok':False,'uncertain':True}; break
    b1=call(lambda a:a.get_balance(),'BAL_AFTER'); print('BAL_AFTER',b1,flush=True)
    try: print('DELTA', int(b1)-int(b0), flush=True)
    except Exception: pass
