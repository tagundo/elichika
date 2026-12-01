"""Stage only the census and bounded stock startup diagnostics for floor 4774."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import runpy
import subprocess

from camera_early_host import load_case

HERE = Path(__file__).resolve().parent


def need(ok, why):
    if not ok:
        raise ValueError(why)


def read(path, limit, secrets=()):
    need(path.is_file() and not path.is_symlink() and path.stat().st_size <= limit, 'bounded private input is required')
    data=path.read_bytes()
    need(len(data) <= limit and not any(secret in data for secret in secrets), 'private input is withheld')
    def invalid(_):
        raise ValueError('non-finite JSON')
    return data, json.loads(data, parse_constant=invalid)


def write(path, data):
    with path.open('xb') as handle:
        handle.write(data)


def serialized(value):
    return (json.dumps(value, indent=2, allow_nan=False) + '\n').encode()


def stage(args):
    need(args.case=='floor4774' and args.live==10006 and args.window in ('floor-bounds-4774','floor-shot46-range','floor-shot46-sort-only'),
         'unapproved hosted floor case')
    _, window, options=load_case(args.case,args.live,args.window,(HERE/'camera1-floor-onset.json').read_bytes())
    original=runpy.run_path(str(HERE.parent/'camera-witness/verify-ci-fixture.py'))
    fixture_file='camera1-fixture.json'
    ranged = window.get('mode') == 'actual-submission-range'
    sort_only = window.get('scope') == 'sort-only'
    capture_file = ('camera1-floor-1000603-sort.json' if sort_only else
                    'camera1-floor-1000603-range.json' if ranged else 'camera1-floor-1000603-4774.json')
    args.out.mkdir(exist_ok=True)
    artifacts=(fixture_file,'camera1-floor-1000603-4774.json','camera1-floor-1000603-range.json',
               'camera1-floor-1000603-sort.json','capture-status.json')
    need(not any((args.out/name).exists() or (args.out/name).is_symlink() for name in artifacts),
         'previous capture output is still present')
    status={'schema':'elichika-floor-4774-capture-status/1','case':args.case,'window':window['id'],'status':'upstream-incomplete',
            'fixtureVerified':False}
    if sort_only:
        status['captureScope']='sort-only'
    exit_code=os.environ.get('CLIENT_EXIT','')
    if exit_code.isascii() and exit_code.isdecimal() and len(exit_code)<=3:
        status['captureProcessExit']=int(exit_code)
    fixture_verified=False
    try:
        _, fixture=read(args.evidence/fixture_file,4096)
        expected={'schema':'elichika-display01-fixture/1','clientAssetId':760565296,'clientAPK':'LLAS_GL_FOVMOD_2026.11.18.7.apk',
                  'clientSHA256':original['CLIENT'],'unitySHA256':original['UNITY'],'fridaServerSHA256':original['FRIDA'],
                  'toolkitSHA':original['TOOLKIT'],'serverSHA':original['SERVER'],'baseAgentSHA256':original['BASE']}
        need(fixture==expected and fixture['toolkitSHA']==args.toolkit and fixture['baseAgentSHA256']==args.base_agent,
             'incorrect original floor fixture')
        fixture_verified=True
        status['fixtureVerified']=True
        write(args.out/fixture_file,serialized(fixture))
    except (OSError,TypeError,ValueError,KeyError,RecursionError):
        pass
    path=args.evidence/'camera1-early-floor4774.json'
    if fixture_verified and path.exists():
        status['status']='diagnostic-withheld'
        try:
            _, account=read(args.credential,32768)
            password=account['password']
            need(isinstance(password,str) and bool(password), 'original account receipt unavailable')
            secrets=(password.encode(),json.dumps(password)[1:-1].encode())
            payload,host=read(path,8*1024*1024,secrets)
            need(set(host)==set('schema case window status reason discovery observer pending receipt'.split()) and
                 host['schema']=='android-early-camera1-run/1' and host['case']==args.case and host['window']==window['id'],
                 'unexpected private floor host packet')
            verify=args.qa/'camera-early-binding/verify-floor-packet.cjs'
            rebound=subprocess.run(['node',str(verify)],input=payload,capture_output=True,timeout=15,check=False)
            need(rebound.returncode==0 and len(rebound.stdout)<=4*1024*1024 and not any(secret in rebound.stdout for secret in secrets),
                 'rebound output is withheld')
            value=json.loads(rebound.stdout)
            need(value.get('captureScope') == window.get('scope'), 'incorrect capture scope')
            unavailable = 'floor-camera1-range-unavailable/1' if ranged else 'floor-camera1-4774-unavailable/1'
            if value['schema']==unavailable:
                need(host['status']=='unavailable' and host['receipt'] is None, 'host did not report missed floor window')
                status.update(status='no-verified-camera-submission',preparedClockBrackets=value['preparedClockBrackets'])
            else:
                expected_schema = 'floor-camera1-renderer-census-range/1' if ranged else 'floor-camera1-renderer-census/1'
                valid_tick=type(value.get('tick')) is int and (
                    round(window['first']*60) <= value['tick'] < round(window['last']*60) if ranged else value['tick']==4774)
                need(value['schema']==expected_schema and host['status']=='captured' and
                     exit_code=='0' and valid_tick and value['fps']==60 and value['chartId']==options['chartId'] and
                     value['queue']==3000 and value['productAdmission'] is False,
                     'host original floor capture incomplete')
                floor=serialized(value)
                need(len(floor)<=4*1024*1024 and not any(secret in floor for secret in secrets),'floor output is withheld')
                write(args.out/capture_file,floor)
                status.update(status='captured',captureSHA256=hashlib.sha256(floor).hexdigest(),orderStatus=value['orderStatus'],
                              preparedClockBrackets=value['preparedClockBrackets'])
        except (OSError,TypeError,ValueError,KeyError,AttributeError,RecursionError,subprocess.TimeoutExpired):
            pass
    write(args.out/'capture-status.json',serialized(status))


if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    for name in ('evidence','out','credential','qa'):
        cli.add_argument('--'+name,required=True,type=Path)
    for name in ('case','window','toolkit','base-agent'):
        cli.add_argument('--'+name,required=True)
    cli.add_argument('--live',required=True,type=int)
    stage(cli.parse_args())
