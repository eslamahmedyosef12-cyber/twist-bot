import json, os, sys, time
sys.path.insert(0, '/downloads/twist-bot-repo')
import twist_helper as th
th.CONNECT_TIMEOUT=25
th.READ_TIMEOUT=40

STATE='/tmp/twist_login_state.json'
PROXIES=[{'http':'http://41.33.173.82:8080','https':'http://41.33.173.82:8080'},
         {'http':'http://41.33.203.115:1981','https':'http://41.33.203.115:1981'}]

def api_for(proxy):
    a=th.TwistMusicAPI()
    if proxy: a.session.proxies.update(proxy)
    return a

def load():
    try: return json.load(open(STATE))
    except Exception: return {}

def save(d):
    json.dump(d, open(STATE,'w'))

mode=sys.argv[1]
st=load()

if mode=='send':
    phone=sys.argv[2]
    last=None
    attempts=0
    for round_no in range(1,5):
      for p in PROXIES:
        attempts+=1
        a=api_for(p)
        t=time.time()
        try:
            formatted=a.send_otp(phone)
            st.update({'phone':formatted,'device_id':a.device_id,'tg_device_id':a.tg_device_id,
                       'session_id':a.session_id,'proxy':p['https'],'otp_at':int(time.time())})
            save(st)
            print('SEND_OK proxy=%s phone=%s in %.1fs (attempt %d)' % (p['https'], formatted, time.time()-t, attempts))
            raise SystemExit(0)
        except th.ApiError as e:
            print('SEND_FAIL proxy=%s kind=%s status=%s in %.1fs msg=%s' % (p['https'], e.kind, e.status, time.time()-t, e.message))
            last=e
            if e.kind != th.ApiError.NETWORK:
                raise SystemExit(1)
        except Exception as e:
            print('SEND_ERR proxy=%s in %.1fs %s: %s' % (p['https'], time.time()-t, type(e).__name__, str(e)[:120]))
    else:
        print('ALL_PROXIES_FAILED')
        sys.exit(1)

elif mode=='verify':
    code=sys.argv[2]
    order=[st['proxy']]+[x['https'] for x in PROXIES if x['https']!=st['proxy']]
    done=False
    for round_no in range(1,5):
      if done: break
      for prox in order:
        a=api_for({'http':prox,'https':prox})
        a.phone=st['phone']; a.device_id=st['device_id']; a.tg_device_id=st['tg_device_id']; a.session_id=st['session_id']
        t=time.time()
        try:
            a.verify_otp(code)
            done=True
            break
        except th.ApiError as e:
            print('VERIFY_FAIL proxy=%s kind=%s status=%s in %.1fs msg=%s' % (prox, e.kind, e.status, time.time()-t, e.message))
            if e.kind != th.ApiError.NETWORK:
                raise SystemExit(1)
    if not done:
        print('VERIFY_ALL_PROXIES_FAILED'); raise SystemExit(1)
    if True:
        try:
            pass
            st.update({'tg_device_id':a.tg_device_id,'token':a.token,'access_token':a.access_token,
                       'tg_token':a.tg_token,'refresh_token':a.refresh_token,'proxy':prox})
            save(st)
            print('VERIFY_OK in %.1fs tgDeviceId=%s token=%s access=%s tg=%s refresh=%s' % (
                time.time()-t, (a.tg_device_id or '')[:8]+'...', 'yes' if a.token else 'no',
                'yes' if a.access_token else 'no', 'yes' if a.tg_token else 'no', 'yes' if a.refresh_token else 'no'))
        except Exception as e:
            print('VERIFY_UNEXPECTED', type(e).__name__, str(e)[:120]); raise SystemExit(1)

elif mode=='status':
    a=api_for({'http':st['proxy'],'https':st['proxy']})
    a.apply_session(st)
    t=time.time()
    try:
        print('BALANCE:', json.dumps(a.get_balance(), ensure_ascii=False)[:400], 'in %.1fs'%(time.time()-t))
    except th.ApiError as e:
        print('BALANCE_FAIL kind=%s status=%s msg=%s' % (e.kind, e.status, e.message))
    try:
        print('PACKAGES:', json.dumps(a.get_packages(), ensure_ascii=False)[:800])
    except th.ApiError as e:
        print('PACKAGES_FAIL kind=%s status=%s msg=%s' % (e.kind, e.status, e.message))
