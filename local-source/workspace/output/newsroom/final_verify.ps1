param([switch]$Live,[switch]$IncludedOnlyConfirmed)
$ErrorActionPreference='Stop'
if ($Live -and -not $IncludedOnlyConfirmed) {throw 'Live checks require included-only billing confirmation.'}
Push-Location $PSScriptRoot
$oldScreens=$env:NEWS_TEST_SCREENS
$oldAutoload=$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD
try {
    $run=Join-Path $PWD ('runs/final_host_'+[guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Path $run | Out-Null
    $env:PYTEST_DISABLE_PLUGIN_AUTOLOAD='1'
    python -B -X utf8 -m pytest -q -p no:cacheprovider --tb=short --basetemp (Join-Path $run 'pytest') test_final.py test_app.py test_agents.py test_delivery.py test_holdout_v2.py test_retrieval.py ../../test_news_agent.py ../../test_evaluation_harness.py ../codex_sdk_migration_audit_01/release_04/test_release.py
    if ($LASTEXITCODE -ne 0) {throw 'Pytest failed.'}
    $env:NEWS_TEST_SCREENS=Join-Path $run 'screens'
    python -B -X utf8 browser_test.py
    if ($LASTEXITCODE -ne 0) {throw 'Browser check failed.'}
    Copy-Item -LiteralPath 'runs/specialists_2e9b737b31cf553c/live.json' -Destination (Join-Path $run 'live.json')
    .qa/Scripts/python.exe -B -X utf8 frameworks.py $run
    if ($LASTEXITCODE -ne 0) {throw 'Framework adapter failed.'}
    python -B -X utf8 -c "import os,sys,json;from pathlib import Path;from quality import promptfoo,save;p=Path(sys.argv[1]);r=promptfoo(p,dict(os.environ));save(p/'security_result.json',r);print(r);sys.exit(0 if r.get('successes')==8 and r.get('exit_code')==0 else 1)" $run
    if ($LASTEXITCODE -ne 0) {throw 'Promptfoo failed. See security_result.json.'}
    if ($Live) {
        ../codex_sdk_migration_audit_01/.venv-sdk/Scripts/python.exe -B -X utf8 ../codex_sdk_migration_audit_01/verify_runtime.py
        if ($LASTEXITCODE -ne 0) {throw 'SDK metadata preflight failed.'}
        python -B -X utf8 specialist_check.py --included-only-confirmed
        if ($LASTEXITCODE -ne 0) {throw 'Specialist development smoke failed.'}
    }
    Write-Output "Verification results saved in $run"
    Write-Output 'Framework metrics used the preserved live development trace. Independent acceptance remains a separate gate.'
} finally {
    $env:NEWS_TEST_SCREENS=$oldScreens
    $env:PYTEST_DISABLE_PLUGIN_AUTOLOAD=$oldAutoload
    Pop-Location
}
