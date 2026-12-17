"""Run the three tasks with an overall deadline and redacted logs."""
import os, time, sys, datetime, smtplib, ssl, subprocess, re, json, fcntl, shutil, gzip, tempfile, hashlib
from email.message import EmailMessage
from pathlib import Path
ROOT=Path('/app')
RAW=ROOT/'gacha_tasks/raw_data'
sys.path.insert(0,str(ROOT/'gacha_tasks/fetch'))
import record_store
os.umask(0o077)
start=time.time()
deadline=time.monotonic()+3600

def check(ok,reason):
    if not ok: raise RuntimeError(reason)

def email(error=None):
    env={}
    for line in Path('/run/secrets/smtp').read_text(encoding='utf-8-sig').splitlines():
        if '=' in line:
            k,v=line.split('=',1)
            env[k.strip()]=v.strip().strip('"\x27')
    with smtplib.SMTP(env['SMTP_SERVER'],int(env['SMTP_PORT']),timeout=25,local_hostname='[127.0.0.1]') as client:
        client.ehlo()
        client.starttls(context=ssl.create_default_context())
        client.ehlo()
        check(client.login(env['SMTP_USERNAME'],env['SMTP_PASSWORD'])[0]==235,'SMTP login error')
        if error is None:
            check(client.noop()[0]==250,'SMTP noop failure')
            print('Alert SMTP auth and NOOP OK, no mail sent')
            return
        message=EmailMessage()
        message['From']=env['EMAIL_FROM']
        message['To']=', '.join(x.strip() for x in re.split('[,;]',env['EMAIL_TO']) if x.strip())
        message['Subject']='[Scheduled Task] ArknightsDataFetch FAILED'
        message.set_content(f"Scheduled backup · {datetime.datetime.now().astimezone().isoformat()}\nArknightsDataFetch failed in {error}.\nReview the scheduler logs.")
        client.send_message(message)

def run(label,script,env):
    print('Starting',label,flush=True)
    proc=subprocess.run([sys.executable,'-u',script],cwd=ROOT,env=env,capture_output=True,timeout=max(1,deadline-time.monotonic()))
    text=(proc.stdout+b'\n'+proc.stderr).decode('utf8','replace')
    if proc.returncode:
        # Never emit raw data, identity, headers, credentials or a screenshot.
        markers=[t for t in ['登录失败','配置文件不存在','获取绑定角色失败','获取玩家信息数据失败','获取签到数据失败','未获取到分类数据','未获取到任何寻访记录','login stage: debug_channel','login stage: debug_timeout','login stage: debug.png','TimeoutError','Incomplete HTTP page','Page API returned an error','Unusable pagination response','SSL','ConnectionError','ModuleNotFoundError','PermissionError','TargetClosedError','net::ERR','10003'] if t in text]
        frames=re.findall(r'File "([^"]+)", line (\d+)',text)
        print(label,'exit',proc.returncode,'safe markers',markers,'frames',[(Path(k).name,n) for k,n in frames[-4:]])
        raise RuntimeError(label+' failed')
    if label=='gacha':
        m=re.search(r'^PAGINATION (\d+) (\d+) (\d+) (\d+)$',text,re.M)
        check(m is not None and int(m[1])==int(m[2]) and min(map(int,m.groups()))>0,'incomplete pagination')
        print('Fetched categories, expected categories, pages, rows:',*m.groups())
    print(label,'done',flush=True)

def fresh(path):
    st=path.stat()
    check(st.st_size>0 and st.st_mtime>=start-2,'missing or stale output')
    return json.loads(path.read_bytes())

def fetch(test):
    env=os.environ.copy()
    daily=ROOT/'daily_tasks'
    gacha=ROOT/'gacha_tasks'
    old=record_store.validate(record_store.load(RAW/'gacha_records.json'))
    if test:
        check(os.access(daily/'raw_data',os.W_OK) and os.access(daily/'archive',os.W_OK) and os.access(RAW,os.W_OK) and os.access(gacha/'analyze/reports',os.W_OK),'mounts not writable')
        snapshots=list((RAW/'backups').glob('*/*.json'))
        for p in snapshots: record_store.verify_backup(p)
        print('Historical records',len(old),'verified backups',len(snapshots))
        email()
    with tempfile.TemporaryDirectory(prefix='ark-job-') as tmp:
        if test:
            daily=Path(tmp)/'daily_tasks'
            gacha=Path(tmp)/'gacha_tasks'
            shutil.copytree(RAW,gacha/'raw_data')
            env.update(DAILY_OUTPUT=str(daily),GACHA_OUTPUT=str(gacha))
        failures=[]
        for label,script in [('daily','daily_tasks/fetch/get_daily_info.py'),('gacha','gacha_tasks/fetch/get_gacha_records.py'),('analysis','gacha_tasks/analyze/gacha_stats.py')]:
            try:
                run(label,script,env)
            except Exception as err:
                failures.append(label)
                print('Phase failure',label,type(err).__name__)
        if failures:
            raise RuntimeError(','.join(failures))
        day=datetime.date.today().isoformat()
        for base in ['player_binding','player_info','attendance']:
            raw=fresh(daily/'raw_data'/(base+'.json'))
            check(json.loads(gzip.decompress((daily/'archive'/day/(base+'.json.gz')).read_bytes()))==raw,'archive mismatch')
        curr=record_store.validate(fresh(gacha/'raw_data/gacha_records.json'))
        indexed={(x['gachaTs'],x['pos']):x for x in curr}
        check(all(indexed.get((x['gachaTs'],x['pos']))==x for x in old),'history mismatch')
        report=fresh(gacha/'analyze/reports/gacha_summary.json')
        check(report['total']==len(curr),'report count mismatch')
        print(json.dumps(dict(test=test,previous=len(old),total=len(curr),summary=report['total'],unchanged=len(old),fresh=5,archives=3,seconds=round(time.time()-start))))
        print('All checks passed')

if __name__=='__main__':
    check(sys.argv[1:] in ([],['--validate']),'invalid mode')
    testing=bool(sys.argv[1:])
    with (RAW/'pipeline.lock').open('a+b') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        try:
            fetch(testing)
        except Exception as exc:
            why=str(exc) if isinstance(exc,RuntimeError) else type(exc).__name__
            print('Run failed',why)
            if not testing:
                try: email(why)
                except Exception as alert_error: print('Alert failure',type(alert_error).__name__)
            sys.exit(1)
