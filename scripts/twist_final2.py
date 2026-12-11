import json, sys, time
sys.path.insert(0,'/downloads/twist-bot-repo')
import twist_helper as th
th.CONNECT_TIMEOUT=15; th.READ_TIMEOUT=30
STATE=sys.argv[1]; SINCE=int(sys.argv[2]) if len(sys.argv)>2 else 0
st=json.load(open(STATE))
proxies=['http://41.33.203.115:1981','http://196.204.80.108:1976','http://41.33.173.82:8080']
def api(prox):
    a=th.TwistMusicAPI(); a.session.proxies.update({'http':prox,'https':prox}); a.apply_session(st); return a
def call(fn,label,attempts=6):
    for i in range(attempts):
        for prox in proxies:
            try:
                out=fn(api(prox)); print('%s OK via %s'%(label,prox),flush=True); return out
            except th.ApiError as e:
                if e.kind!=th.ApiError.NETWORK: print('%s err %s'%(label,e.status),flush=True); return None
    return None
b=call(lambda a:a.get_balance(),'BALANCE'); print('BALANCE =', b, flush=True)
items=call(lambda a:a.get_history(),'HISTORY')
if items:
    new=[i for i in items if isinstance(i.get('date'),int) and i['date']>=SINCE and i.get('type')=='REWARD']
    print('NEW REWARDS:', len(new), flush=True)
    tot=0
    for i in new:
        print('  +%s | %s' % (i.get('amount'), i.get('description')), flush=True)
        try: tot+=int(i.get('amount') or 0)
        except Exception: pass
    print('TOTAL_NEW =', tot, flush=True)
