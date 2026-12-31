"""One mixed synthetic endpoint request. Only successful evidence enables the UI policy."""
import argparse,json,secrets
from archive import HERE
from quality import fixture,pilot_run,save
from publication_gate import hashes,verify_freeze
from sol_agents import session,routes,POLICIES,APPROVED_MODELS,inspect_catalog

def failed_conditions(report,row,routing):
    calls=row['trace']['calls']
    failures=[]
    def compare(label,actual,expected):
        if actual!=expected:
            failures.append(f'{label}: expected {expected}, observed {actual}')
    compare('correct cases',report['correct'],1)
    compare('access denials',report['denials'],3)
    compare('SDK calls',len(calls),4)
    compare('role coverage',sorted({c['role'] for c in calls}),sorted(routing))
    for call in calls:
        role=call['role']
        compare(role+' SDK model',call.get('sdk_thread_model'),routing.get(role))
        compare(role+' SDK stage',call.get('stage'),'json_decoded')
    compare('workflow status',row['trace']['status'],'completed')
    compare('tool sequence',row['tools'],row['expected_tools'])
    for label,passed in row.get('checks',{}).items():
        compare(label,passed,True)
    return failures

def validated(routing):
    for path in (HERE/'runs').glob('specialists_*/validated.json'):
        record=json.loads(path.read_text(encoding='utf8'))
        if record['routing']==routing and record['hashes']==hashes():return True
    return False

def catalog_only():
    verify_freeze()
    try:
        status=inspect_catalog()
    except Exception as error:
        raise SystemExit('Catalog unavailable: '+type(error).__name__+'. No model turn sent.') from None
    for family,model in APPROVED_MODELS.items():
        print(f'{family} ({model}): {status[family]}')
    print('Metadata only. No model turn sent. Live validation still required.')
    if any(status[name]!='compatible' for name in POLICIES['specialists'].values()):
        raise SystemExit('Specialist routing blocked. No fallback.')

def main():
    verify_freeze()
    folder=HERE/'runs'/('specialists_'+secrets.token_hex(8))
    folder.mkdir(parents=True)
    print(folder,flush=True)
    try:
        with session(True) as runtime:
            save(folder/'authenticated_catalog.json',runtime.catalog)
            print(runtime.catalog,flush=True)
            missing=sorted(set(POLICIES['specialists'].values())-runtime.catalog.keys())
            if missing:print('Unavailable or incompatible:',', '.join(missing),flush=True)
            routing=routes(runtime.catalog,'specialists')
    except Exception as error:
        diagnostic=dict(stage='catalog',error=type(error).__name__,model_calls=0)
        if 'Could not find home directory' in str(error):diagnostic['reason']='Could not find home directory'
        save(folder/'blocked.json',diagnostic)
        raise SystemExit(str(diagnostic)) from None
    path,cases=fixture(folder)
    report=pilot_run(folder,'specialists',(path,[cases[-1]]))
    save(folder/'summary.json',report)
    row,=json.loads((folder/'live.json').read_text(encoding='utf8'))
    failures=failed_conditions(report,row,routing)
    if failures:
        save(folder/'failed_conditions.json',failures)
        raise RuntimeError(' | '.join(failures))
    save(folder/'validated.json',dict(hashes=hashes(),routing=routing))
    print('Specialist mixed workflow verified')

if __name__=='__main__':
    p=argparse.ArgumentParser()
    group=p.add_mutually_exclusive_group(required=True)
    group.add_argument('--included-only-confirmed',action='store_true')
    group.add_argument('--prepare-only',action='store_true')
    group.add_argument('--catalog-only',action='store_true',help='Check authenticated model compatibility without inference')
    args=p.parse_args()
    if args.catalog_only:
        catalog_only()
    elif args.prepare_only:
        verify_freeze()
        folder=HERE/'runs'/('specialist_prepare_'+secrets.token_hex(8))
        folder.mkdir(parents=True)
        path,cases=fixture(folder)
        print('Fresh synthetic fixture prepared. No inference.',folder)
    else:
        main()
