import json, sys, time
sys.path.insert(0,'/downloads/twist-bot-repo')
import twist_helper as th
th.CONNECT_TIMEOUT=20; th.READ_TIMEOUT=50
STATE=sys.argv[1]; IDS=json.loads(sys.argv[2])
st=json.load(open(STATE))
proxies=['http://41.33.203.115:1981','http://41.33.173.82:8080','http://196.204.80.108:1976']
start=time.time(); BUDGET=95
def api(prox):
    a=th.TwistMusicAPI(); a.session.proxies.update({'http':prox,'https':prox}); a.apply_session(st); return a
posted=[]
for tid in IDS:
    if time.time()-start>BUDGET: break
    done=False
    for prox in proxies:
        try:
            a=api(prox)
            r=a.post_action((th.PATH_TASK_ACTION.format(task_id=tid),th.PATH_TASK_ACTION_ALT.format(task_id=tid)),'action')
            print('%s -> %s via %s'%(tid,r.status_code,prox),flush=True); posted.append(tid); done=True; break
        except th.ApiError as e:
            if e.kind!=th.ApiError.NETWORK:
                print('%s -> ERR %s'%(tid,e.status),flush=True); posted.append(tid); done=True; break
            print('%s timeout via %s'%(tid,prox),flush=True)
    if not done: print('%s UNPOSTED'%tid,flush=True)
print('POSTED_THIS_RUN', json.dumps(posted), flush=True)
