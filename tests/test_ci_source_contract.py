"""Source-contract checks for complete migrated CI, not hosted execution proof."""

import pytest
from pathlib import Path

WORKFLOW = Path(__file__).resolve().parents[1] / '.github/workflows/tests.yml'
REPO_ROOT = Path(__file__).resolve().parents[1]



def test_linux_ci_migrates_before_complete_suite():
    source = WORKFLOW.read_text(encoding="utf-8")
    linux = source.split('  test:', 1)[1].split('  windows:', 1)[0]
    assert linux.index('python -m scripts.initialize_database') < linux.index('python -m scripts.run_ci_suite')
    assert 'postgres:16' in linux


def test_windows_ci_uses_real_isolated_database_and_complete_suite():
    source = WORKFLOW.read_text(encoding="utf-8")
    windows = source.split('  windows:', 1)[1].split('  package-source:', 1)[0]
    assert 'ci_placeholder' not in windows
    assert '127.0.0.1:55432/hotel_test' in windows
    assert '--auth=scram-sha-256' in windows
    assert 'Refusing to reuse an existing CI cluster' in windows
    assert windows.index('initdb.exe') < windows.index('python -m scripts.initialize_database')
    assert windows.index('python -m scripts.initialize_database') < windows.index('python -m scripts.run_ci_suite')
    assert '--ignore' not in windows
    assert 'if: always()' in windows
    assert '-m fast -w stop' in windows
    assert 'GITHUB_PATH' in windows


def test_source_packaging_still_requires_both_verified_jobs():
    source = WORKFLOW.read_text(encoding="utf-8").split('  package-source:', 1)[1]
    assert 'needs: [test, windows]' in source
    assert 'Refusing to package local/private data' in source
    assert 'actions/upload-artifact@v4' not in source


def test_complete_inventory_dispatch_no_missing_files():
    from scripts.run_ci_suite import assignments,CYCLE_FILES
    root=WORKFLOW.parents[2]
    plan=assignments(root)
    files=[f for _,group in plan for f in group]
    expected=sorted(p.relative_to(root).as_posix() for p in (root/'tests').rglob('test_*.py'))
    assert sorted(files)==expected and len(files)==len(set(files))
    assert plan[0][0].startswith('synthetic_leave_') and plan[1][0].startswith('synthetic_cycle_')
    assert set(plan[1][1])==CYCLE_FILES
    script=(root/'scripts/run_ci_suite.py').read_text(encoding="utf-8")
    assert 'create_all' not in script and '--ignore' not in script and "'-k'" not in script
    assert "'CREATE DATABASE {}'" in script and "'DROP DATABASE {}'" in script
    assert 'if not files' in script and 'name already exists' in script


def test_cleanup_metadata_precedes_windows_start():
    windows=WORKFLOW.read_text(encoding="utf-8").split('  windows:',1)[1].split('  package-source:',1)[0]
    assert windows.index('HONY_CI_PG_DATA=$cluster') < windows.index('-w start')
    assert 'permissions:\n  contents: read' in WORKFLOW.read_text(encoding="utf-8")


def test_windows_unicode_database_not_os_ansi_default():
    assert '--encoding=UTF8 --locale=C' in WORKFLOW.read_text(encoding="utf-8")


def test_dispatcher_migrates_and_runs_every_file_and_cleans(monkeypatch, tmp_path):
    from scripts import run_ci_suite as runner
    real_workflow_files = runner.workflow_files
    monkeypatch.setattr(runner, "workflow_files", lambda root: real_workflow_files(REPO_ROOT))
    real_assignments = runner.assignments
    monkeypatch.setattr(runner, "assignments", lambda root: real_assignments(REPO_ROOT))
    real_retryable = runner.retryable_files
    monkeypatch.setattr(runner, "retryable_files", lambda root, files: real_retryable(REPO_ROOT, files))
    import psycopg
    calls=[];commands=[]
    class Cursor:
        def fetchone(self):return None
    class Connection:
        def __enter__(self):return self
        def __exit__(self,*_):pass
        def execute(self,query,params=None):calls.append((str(query),params));return Cursor()
    monkeypatch.setattr(psycopg,'connect',lambda *a,**k:Connection())
    monkeypatch.setenv('DATABASE_URL','postgresql+psycopg://synthetic@127.0.0.1/hotel_test')
    monkeypatch.setattr(runner, 'run_killing_the_whole_tree',lambda args,**kw:commands.append((args,kw)))
    runner.main(tmp_path)
    pytest_runs=[c for c in commands if c[0][2:3]==['pytest']]
    inits=[c for c in commands if c[0][-1]=='scripts.initialize_database']
    # One database per session , and one of its own for every workflow acceptance file: those leave
    # rows the next file in the same database collides with (uq_payroll_runs_period_start). This used to pin two
    # databases and two initialisers, then one per session.
    plan=runner.assignments(WORKFLOW.parents[2])
    isolated=runner.workflow_files(WORKFLOW.parents[2])
    expected=[(database,subset) for name,files in plan
              for number,group in enumerate(runner.session_groups(files),1)
              for database,subset in runner.database_runs(f'{name}_s{number}',group,isolated)]
    databases=len(expected)
    assert len(inits)==databases and len(pytest_runs)==databases and len(commands)==2*databases
    assert commands[0][0][-1]=='scripts.initialize_database'
    for (database,_),call in zip(expected,pytest_runs):
        assert database in call[1]['env']['DATABASE_URL'], database
    assert all(c[1]['timeout']==runner.SESSION_TIMEOUT for c in pytest_runs)
    actual=[f for c in pytest_runs for f in c[0][4:]]
    assert sorted(actual)==sorted(f for _,files in plan for f in files)
    assert len(actual)==len(set(actual))
    assert sum('CREATE DATABASE' in query for query,_ in calls)==databases
    assert sum('DROP DATABASE' in query for query,_ in calls)==databases
    # No file that builds a workflow of its own shares its database with anything.
    for database,subset in expected:
        for file in subset:
            if file.endswith('_acceptance.py') or file in isolated:
                assert subset==[file], (database,subset)


def sessions_expected(runner):
    """How many databases the runner must create and drop: one per session, plus one of its own for every workflow
    acceptance file inside it ."""
    isolated=runner.workflow_files(WORKFLOW.parents[2])
    return sum(len(runner.database_runs(f's{number}',group,isolated))
               for _,files in runner.assignments(WORKFLOW.parents[2])
               for number,group in enumerate(runner.session_groups(files),1))


def test_dispatcher_failure_still_cleans_owned_databases(monkeypatch):
    from scripts import run_ci_suite as runner
    import psycopg,subprocess,pytest
    calls=[]
    class Cursor:
        def fetchone(self):return None
    class Connection:
        def __enter__(self):return self
        def __exit__(self,*_):pass
        def execute(self,query,params=None):calls.append(str(query));return Cursor()
    monkeypatch.setattr(psycopg,'connect',lambda *a,**k:Connection())
    monkeypatch.setenv('DATABASE_URL','postgresql+psycopg://synthetic@127.0.0.1/hotel_test')
    def failure(*a,**k):raise subprocess.CalledProcessError(1,a[0])
    monkeypatch.setattr(runner, 'run_killing_the_whole_tree',failure)
    with pytest.raises(subprocess.CalledProcessError):runner.main()
    # One database per session, not one per shard: sessions in one database polluted each other, so
    # every session now gets its own freshly migrated database and the runner drops exactly the ones it created.
    expected=sessions_expected(runner)
    assert expected>2 and sum('DROP DATABASE' in query for query in calls)==expected



def test_actual_initializer_uses_migration_not_schema_shortcut():
    root=WORKFLOW.parents[2]
    source=(root/'scripts/initialize_database.py').read_text(encoding="utf-8")
    assert 'command.upgrade(config, "head")' in source
    assert 'create_all' not in source and '.stamp(' not in source


def test_nonloopback_and_query_override_refuse_before_connection(monkeypatch):
    from scripts import run_ci_suite as runner
    import psycopg,pytest
    def forbidden(*a,**k):raise AssertionError('must not connect')
    monkeypatch.setattr(psycopg,'connect',forbidden)
    for value in ('postgresql+psycopg://synthetic@remote.invalid/hotel_test',
                  'postgresql+psycopg://synthetic@127.0.0.1/hotel_test?host=remote.invalid',
                  'postgresql+psycopg://synthetic@127.0.0.1/hotel_test?service=external'):
        monkeypatch.setenv('DATABASE_URL',value)
        with pytest.raises(RuntimeError,match='loopback'):runner.main()


def test_collision_never_creates_or_drops_existing_db(monkeypatch):
    from scripts import run_ci_suite as runner
    import psycopg,pytest
    calls=[]
    class Cursor:
        def fetchone(self):return (1,)
    class Connection:
        def __enter__(self):return self
        def __exit__(self,*_):pass
        def execute(self,q,params=None):calls.append(str(q));return Cursor()
    monkeypatch.setattr(psycopg,'connect',lambda *a,**k:Connection())
    monkeypatch.setenv('DATABASE_URL','postgresql+psycopg://synthetic@127.0.0.1/hotel_test')
    with pytest.raises(RuntimeError,match='already exists'):runner.main()
    assert not any('CREATE DATABASE' in q or 'DROP DATABASE' in q for q in calls)


def test_empty_cycle_inventory_refuses(tmp_path):
    from scripts.run_ci_suite import assignments
    import pytest
    (tmp_path/'tests').mkdir()
    (tmp_path/'tests/test_only.py').write_text('')
    with pytest.raises(RuntimeError):assignments(tmp_path)


def test_drop_failure_preserves_primary_child_error(monkeypatch,capsys):
    from scripts import run_ci_suite as runner
    import psycopg,subprocess,pytest
    drops=[]
    class Cursor:
        def fetchone(self):return None
    class Connection:
        def __enter__(self):return self
        def __exit__(self,*_):pass
        def execute(self,q,params=None):
            if 'DROP DATABASE' in str(q):
                drops.append(str(q));raise RuntimeError('Synthetic cleanup failure')
            return Cursor()
    monkeypatch.setattr(psycopg,'connect',lambda *a,**k:Connection())
    monkeypatch.setenv('DATABASE_URL','postgresql+psycopg://synthetic@127.0.0.1/hotel_test')
    original=subprocess.CalledProcessError(7,['synthetic-child'])
    def fail(*a,**k):raise original
    monkeypatch.setattr(runner, 'run_killing_the_whole_tree',fail)
    with pytest.raises(subprocess.CalledProcessError) as caught:runner.main()
    assert caught.value is original and len(drops)==sessions_expected(runner)
    assert 'cleanup failed for owned databases' in capsys.readouterr().err


def test_drop_failure_after_success_is_not_silent(monkeypatch, tmp_path):
    from scripts import run_ci_suite as runner
    real_workflow_files = runner.workflow_files
    monkeypatch.setattr(runner, "workflow_files", lambda root: real_workflow_files(REPO_ROOT))
    real_assignments = runner.assignments
    monkeypatch.setattr(runner, "assignments", lambda root: real_assignments(REPO_ROOT))
    real_retryable = runner.retryable_files
    monkeypatch.setattr(runner, "retryable_files", lambda root, files: real_retryable(REPO_ROOT, files))
    import psycopg,pytest
    class Cursor:
        def fetchone(self):return None
    class Connection:
        def __enter__(self):return self
        def __exit__(self,*_):pass
        def execute(self,q,params=None):
            if 'DROP DATABASE' in str(q):raise RuntimeError('Synthetic cleanup failure')
            return Cursor()
    monkeypatch.setattr(psycopg,'connect',lambda *a,**k:Connection())
    monkeypatch.setenv('DATABASE_URL','postgresql+psycopg://synthetic@127.0.0.1/hotel_test')
    monkeypatch.setattr(runner, 'run_killing_the_whole_tree',lambda *a,**k:None)
    with pytest.raises(RuntimeError,match='cleanup failed'):runner.main(tmp_path)



def test_windows_cleanup_does_not_stop_never_started_cluster():
    source=WORKFLOW.read_text(encoding="utf-8")
    cleanup=source.split('      - name: Stop isolated Windows PostgreSQL cluster',1)[1].split('  package-source:',1)[0]
    assert cleanup.index(' status') < cleanup.index('-m fast -w stop')
    assert '$status -eq 0' in cleanup and '$status -ne 3' in cleanup
    assert 'cluster retained for diagnosis' in cleanup
    assert cleanup.index('-m fast -w stop') < cleanup.index('Remove-Item')
    assert 'GITHUB_ENV' not in cleanup



def test_children_have_bounded_migration_and_suite_timeouts():
    from scripts import run_ci_suite as runner
    source=(WORKFLOW.parents[2]/'scripts/run_ci_suite.py').read_text(encoding="utf-8")
    # Both children go through the tree-killing helper: the migration at 120 s, the suite at the session cap. A plain
    # `subprocess.run(timeout=...)` kills the child and then waits on pipes a grandchild still holds open, which is how a
    # Windows shard sat on one migration for two and a half hours past its timeout (job 152810509841, 15 Dec 2026).
    assert 'timeout=120' in source
    assert 'timeout=SESSION_TIMEOUT' in source and runner.SESSION_TIMEOUT==1500
    assert 'check=True,timeout=120' not in source, 'the migration still runs through subprocess.run'
    assert 'check=True,timeout=SESSION_TIMEOUT' not in source, 'a session still runs through subprocess.run'
    assert WORKFLOW.read_text(encoding="utf-8").count('timeout-minutes: 45')==1
    assert WORKFLOW.read_text(encoding="utf-8").count('timeout-minutes: 75')==0
    # Windows job raised from 90 to 105 after run 45935465700 took about 85 min, then to 180 after three runs were cancelled at 105 on slower runners.
    # Linux job raised from 90 to 160 in batch 46: five 1800 s sessions plus the setup reserve is 9,600 s, and 90
    # minutes could not hold a session that hit its own cap (run 47643395646).
    assert WORKFLOW.read_text(encoding="utf-8").count('timeout-minutes: 90')==0
    assert WORKFLOW.read_text(encoding="utf-8").count('timeout-minutes: 160')==1
    assert WORKFLOW.read_text(encoding="utf-8").count('timeout-minutes: 180')==1
    assert 'timeout-minutes: 180' in WORKFLOW.read_text(encoding="utf-8").split('  windows:',1)[1].split('steps:',1)[0]
    assert 'timeout-minutes: 160' in WORKFLOW.read_text(encoding="utf-8").split('  test:',1)[1].split('  windows:',1)[0]
    assert '[version]$_.Name' not in WORKFLOW.read_text(encoding="utf-8")


def _best_contiguous_ratio(weights, count):
    """The smallest max/min ratio any contiguous split of `weights` into `count` chunks can reach.

    Independent of scripts.run_ci_suite on purpose: the shipped planner and this bound must not share the code that
    decides what "balanced" means, or the check would only be agreeing with itself.
    """
    prefix=[0]
    for weight in weights:
        prefix.append(prefix[-1]+weight)
    size=len(weights)
    layers=[[None]*(size+1) for _ in range(count+1)]
    layers[0][0]=[(float('inf'),0)]
    for c in range(1,count+1):
        for j in range(c,size+1):
            candidates=[]
            for i in range(c-1,j):
                if not layers[c-1][i]:
                    continue
                segment=prefix[j]-prefix[i]
                for smallest,largest in layers[c-1][i]:
                    candidates.append((min(smallest,segment),max(largest,segment)))
            if not candidates:
                continue
            candidates.sort(key=lambda pair:(-pair[0],pair[1]))
            kept=[];best=float('inf')
            for pair in candidates:
                if pair[1]<best:
                    kept.append(pair);best=pair[1]
            layers[c][j]=kept
    return min(largest/smallest for smallest,largest in layers[count][size])


def test_the_balance_check_rejects_a_lopsided_split():
    """The derived check has to bite: a plan that ignores the weights is refused by the same comparison."""
    import json
    from pathlib import Path
    root=WORKFLOW.parents[2]
    seconds=json.loads((root/'scripts/ci_linux_seconds.json').read_text(encoding='utf-8'))['seconds']
    files=sorted(seconds)
    weights=[seconds[f] for f in files]
    optimal=_best_contiguous_ratio(weights,6)
    even=len(files)//6
    lopsided=[files[:even*5],files[even*5:]]
    planned=[sum(seconds[f] for f in group) for group in lopsided]
    assert max(planned)/min(planned)>optimal*1.02


def test_linux_plan_fits_the_session_cap_and_the_job_ceiling():
    """Run 47643395646 lost session 3 of 5 to the 1800 s cap at 73% with every test passing.

    The cap, the chunk count, the planned sessions and the job ceiling are one budget: a plan that does not fit
    the cap is refused at plan time, and the cap times the chunk count plus the setup reserve must fit the job.
    """
    import json
    from scripts import run_ci_suite as runner
    root=WORKFLOW.parents[2]
    seconds=json.loads((root/'scripts/ci_linux_seconds.json').read_text(encoding='utf-8'))['seconds']
    files=runner.assignments(root)[0][1]
    groups=runner.linux_chunks(files)
    planned=[sum(seconds.get(f,30) for f in group) for group in groups]
    assert len(groups)==runner.LINUX_CHUNKS==6
    assert runner.LINUX_CHUNKS*runner.SESSION_TIMEOUT+runner.LINUX_RESERVE<=runner.LINUX_JOB_CEILING
    assert runner.LINUX_JOB_CEILING==160*60
    assert 'timeout-minutes: 160' in WORKFLOW.read_text(encoding='utf-8').split('  test:',1)[1].split('  windows:',1)[0]
    # Measured basis, 6 Dec 2026: the map sums to 4,938 s over 728 files, so the balanced plan is about 1,000 s a
    # session and stays well inside the 1,260 s (0.7 of the cap) the dispatcher enforces. Added 8 Dec 2026:
    # tests/test_monthly_overtime_gate.py, measured 7 s on the dev box, joins the overtime shard.
    # What protects the run is the margin a session has left, not how evenly the work is spread: a session that runs
    # past the cap is killed by the job, and one that sits at 70% of it has room to be reported instead. The balance
    # window moved from 1.05 to 1.10 when the plan went to six sessions: the measured map lands at 823-884 s a session,
    # a 7.4% spread that a 1.05 window cannot hold, while every session keeps 41% of its cap in hand.
    assert max(planned)<=runner.SESSION_TIMEOUT*runner.LINUX_PLAN_HEADROOM
    assert max(planned)<=0.70*runner.SESSION_TIMEOUT
    # The balance check is derived, never a constant: this file computes the best max/min ratio any contiguous split
    # into the same number of sessions can reach, and the shipped plan has to sit within 2% of it. A fixed window
    # (this assertion used to be `<= 1.10 * min`) can be widened to make a bad plan pass; this one moves with the
    # measured map, so adding a heavy file or changing the chunker shows up as a failure instead. Context, measured
    # 10 Dec 2026 on the 824-file map: shipped 1.085 against an optimum of 1.061, which is why the split rule changed
    # as well as the check.
    optimal=_best_contiguous_ratio([seconds[f] for f in files],runner.LINUX_CHUNKS)
    assert max(planned)/min(planned)<=optimal*1.02


def test_linux_timing_map_covers_the_tracked_inventory():
    import json
    import subprocess
    from scripts import run_ci_suite as runner
    root=WORKFLOW.parents[2]
    seconds=json.loads((root/'scripts/ci_linux_seconds.json').read_text(encoding='utf-8'))['seconds']
    tracked=sorted(f for f in subprocess.check_output(['git','-C',str(root),'ls-files','tests'],text=True).splitlines()
                   if Path(f).name.startswith('test_') and f.endswith('.py') and f not in runner.CYCLE_FILES)
    missing=sorted(set(tracked)-set(seconds)); extra=sorted(set(seconds)-set(tracked))
    assert sorted(seconds)==tracked, (
        f"scripts/ci_linux_seconds.json does not match the tracked test files. "
        f"Add a measured weight for each missing file: {missing}. Remove the entries for files that no longer exist: {extra}.")
    assert all(type(v) is int and v>0 for v in seconds.values())


def test_cleanup_connection_failure_preserves_primary(monkeypatch,capsys):
    from scripts import run_ci_suite as runner
    import psycopg,pytest,subprocess
    class Cursor:
        def fetchone(self):return None
    class Connection:
        def __enter__(self):return self
        def __exit__(self,*_):pass
        def execute(self,*a):return Cursor()
    count=0
    def connect(*a,**k):
        nonlocal count
        count+=1
        if count==2:raise RuntimeError('Synthetic cleanup connection failure')
        return Connection()
    monkeypatch.setattr(psycopg,'connect',connect)
    monkeypatch.setenv('DATABASE_URL','postgresql+psycopg://synthetic@127.0.0.1/hotel_test')
    failure=subprocess.TimeoutExpired('synthetic-child',1)
    def fail(*a,**k):raise failure
    monkeypatch.setattr(runner, 'run_killing_the_whole_tree',fail)
    with pytest.raises(subprocess.TimeoutExpired) as caught:runner.main()
    assert caught.value is failure
    assert 'cleanup failed for owned databases' in capsys.readouterr().err



def test_windows_owned_leaf_validated_before_recursive_removal():
    source=WORKFLOW.read_text(encoding="utf-8")
    start=source.split('      - name: Initialize isolated Windows PostgreSQL cluster',1)[1].split('      - name: Apply full Windows',1)[0]
    assert start.index('HONY_CI_PG_OWNER=$owner') < start.index('& "$pgBin\\initdb.exe"')
    cleanup=source.split('      - name: Stop isolated Windows PostgreSQL cluster',1)[1].split('  package-source:',1)[0]
    assert cleanup.index('$actual -ne $expected') < cleanup.index('Remove-Item')
    assert cleanup.index('CI cleanup ownership mismatch') < cleanup.index('Remove-Item')



def test_ci_has_no_hosted_artifact_or_dependency_cache_storage():
    source=WORKFLOW.read_text(encoding="utf-8")
    assert 'actions/upload-artifact' not in source
    assert 'actions/cache' not in source
    assert 'cache: pip' not in source
    assert 'git archive --format=zip' in source
    assert 'Source archive hygiene check passed.' in source


def test_linux_dump_restore_tools_match_service_major_and_fail_closed():
    linux=WORKFLOW.read_text(encoding="utf-8").split('  test:',1)[1].split('  windows:',1)[0]
    assert 'postgres:16' in linux
    assert 'pg_bin=/usr/lib/postgresql/16/bin' in linux
    assert 'postgresql-client-16' in linux
    assert 'set -euo pipefail' in linux
    assert '"$pg_bin/pg_dump" --version' in linux
    assert '"$pg_bin/pg_restore" --version' in linux
    assert 'echo "$pg_bin" >> "$GITHUB_PATH"' in linux
    assert linux.index('Select PostgreSQL 16 client tools') < linux.index('python -m scripts.initialize_database')
    assert '--exit-on-error' in (WORKFLOW.parents[2]/'tests/test_sync_uid_roundtrip.py').read_text(encoding="utf-8")


def test_linux_next_step_verifies_effective_path_not_only_candidate_binary():
    linux=WORKFLOW.read_text(encoding="utf-8").split('  test:',1)[1].split('  windows:',1)[0]
    assert 'runs-on: ubuntu-24.04' in linux
    assert 'runs-on: ubuntu-latest' not in linux
    assert 'command -v pg_dump' in linux and 'command -v pg_restore' in linux
    assert 'test "$(command -v pg_dump)" = /usr/lib/postgresql/16/bin/pg_dump' in linux
    assert 'test "$(command -v pg_restore)" = /usr/lib/postgresql/16/bin/pg_restore' in linux
    assert linux.index('Select PostgreSQL 16 client tools') < linux.index('Verify effective PostgreSQL client selection') < linux.index('python -m scripts.initialize_database')


def test_leave_shard_chunks_are_complete_disjoint_ordered_and_balanced(monkeypatch):
    """Each platform's plan is complete, contiguous and inside its own ceiling, measured on its own map.

    This test used to plan with `linux_chunks` and measure with `session_planning_seconds`, which reads the Linux map on
    Linux and the Windows map on Windows. On a Windows runner the Linux plan was then checked against the Linux ceiling
    using Windows seconds: 1,817 s against 1,050 s, red on Windows only, with nothing wrong with either plan. The plan is
    now the one the runner itself uses for that platform, measured by the same function that balances it, against that
    platform's ceiling - and both platforms are checked here, so the test says the same thing wherever it runs.
    """
    from scripts import run_ci_suite as runner

    files = runner.assignments(WORKFLOW.parents[2])[0][1]
    assert len(files) >= runner.CHUNKS * 10, 'the leave group is planned in chunks only above this size'

    for platform, ceiling in (('linux', runner.LINUX_PLAN_HEADROOM * runner.SESSION_TIMEOUT),
                              ('win32', runner.WINDOWS_SESSION_TARGET)):
        monkeypatch.setattr(runner.sys, 'platform', platform)
        groups = runner.session_groups(files)
        assert [f for g in groups for f in g] == files, platform
        assert len({f for g in groups for f in g}) == len(files), platform
        weights = [runner.session_planning_seconds(group) for group in groups]
        assert max(weights) <= ceiling, (platform, max(weights), ceiling)
        assert max(weights) <= 1.45 * min(weights), (platform, weights)


def test_chunk_refuses_empty_or_lost_files():
    import pytest
    from scripts import run_ci_suite as runner
    with pytest.raises(RuntimeError):runner.chunks(['tests/test_a.py'])




@pytest.mark.parametrize('failure_kind', ['exit', 'timeout'])
def test_failed_session_does_not_hide_later_chunks_or_cycle(monkeypatch, tmp_path, failure_kind):
    """The failure is injected, not borrowed from a file that happens to fail.

    A session that fails must not hide the chunks after it, and the failure has to be this test's own decision: it used
    to lean on a stub name that did not exist on disk, which made the retry fail for a reason of its own and made the
    test's outcome depend on the tree rather than on the code it checks (15 Dec 2026).
    """
    from scripts import run_ci_suite as runner
    import psycopg, subprocess, sys
    # The Linux plan, so the session layout does not depend on which platform runs the suite.
    monkeypatch.setattr(sys, 'platform', 'linux')
    queries=[]; commands=[]
    class Cursor:
        def fetchone(self): return None
    class Connection:
        def __enter__(self): return self
        def __exit__(self,*_): pass
        def execute(self,query,params=None): queries.append(str(query)); return Cursor()
    monkeypatch.setattr(psycopg,'connect',lambda *a,**k:Connection())
    monkeypatch.setenv('DATABASE_URL','postgresql+psycopg://synthetic@127.0.0.1/hotel_test')
    def run(args, **kw):
        commands.append((args,kw))
        if args[2:3] == ['pytest'] and len([x for x,_ in commands if x[2:3] == ['pytest']]) == 1:
            if failure_kind == 'exit': raise subprocess.CalledProcessError(1,args)
            raise subprocess.TimeoutExpired(args,1800)
    # A session name of this test's own: the runner writes ci-session-<name>-<n>.log and ci-progress-<name>-<n>.log in
    # the repository root, and a test that reuses a real session's name writes its fake failure into the file a real
    # session reads. On the Windows runner that is exactly what happened: the fake FAILED line named a real test file, the
    # runner treated it as a collision, retried that file alone and reported it red (15 Dec 2026).
    real_assignments = runner.assignments
    real_workflow_files = runner.workflow_files
    monkeypatch.setattr(runner, 'assignments', lambda root: [('contract_probe_ci', real_assignments(REPO_ROOT)[0][1])])
    monkeypatch.setattr(runner, 'workflow_files', lambda root: real_workflow_files(REPO_ROOT))
    monkeypatch.setattr(runner, 'run_killing_the_whole_tree',run)
    with pytest.raises(RuntimeError, match='CI suite failed in sessions: contract_probe_ci:1'):
        runner.main(tmp_path)
    # The injection has to reach the call it is aimed at. Without this counter a runner that never ran a pytest call
    # would fail the same way for the wrong reason, and a fix to the injection would look like a fix to the runner.
    pytest_calls=[c for c,_ in commands if c[2:3] == ['pytest']]
    assert len(pytest_calls) == sessions_expected(runner), 'the injected failure never reached the pytest calls'
    assert [c[4:] for c in pytest_calls][0], 'the first pytest call carried no files'
    actual=[f for c,_ in commands if c[2:3] == ['pytest'] for f in c[4:]]
    expected=[f for _,files in runner.assignments(WORKFLOW.parents[2]) for f in files]
    assert sorted(actual)==sorted(expected) and len(actual)==len(set(actual))
    assert sum('DROP DATABASE' in q for q in queries)==sessions_expected(runner)


def test_a_failure_without_a_collision_marker_is_never_retried(monkeypatch, tmp_path):
    """The fallback must not hide a real failure: an ordinary red session is reported red, with no retry at all."""
    from scripts import run_ci_suite as runner
    real_workflow_files = runner.workflow_files
    monkeypatch.setattr(runner, "workflow_files", lambda root: real_workflow_files(REPO_ROOT))
    real_assignments = runner.assignments
    monkeypatch.setattr(runner, "assignments", lambda root: real_assignments(REPO_ROOT))
    real_retryable = runner.retryable_files
    monkeypatch.setattr(runner, "retryable_files", lambda root, files: real_retryable(REPO_ROOT, files))
    import psycopg, subprocess, pytest as pytest_module
    pytest_calls = []
    class Cursor:
        def fetchone(self): return None
    class Connection:
        def __enter__(self): return self
        def __exit__(self,*_): pass
        def execute(self,query,params=None): return Cursor()
    monkeypatch.setattr(psycopg,'connect',lambda *a,**k:Connection())
    monkeypatch.setenv('DATABASE_URL','postgresql+psycopg://synthetic@127.0.0.1/hotel_test')
    def fake_run(args,**kw):
        if args[2:3] == ['pytest']:
            pytest_calls.append(list(args[4:]))
            raise subprocess.CalledProcessError(1,args,output='FAILED tests/a.py::test_one\nassert 1 == 2\n')
        return None
    monkeypatch.setattr(runner, 'run_killing_the_whole_tree',fake_run)
    with pytest_module.raises(RuntimeError,match='CI suite failed in sessions'):
        runner.main(tmp_path)
    # One call per session database, and not one retry: no collision marker, so nothing is re-run alone.
    assert len(pytest_calls) == sessions_expected(runner)


@pytest.mark.parametrize("retry_codes,expect_raise,expect_retried", [((0, 0), False, 2), ((0, 1), True, 1)])
def test_a_collision_retry_isolates_or_keeps_the_failure_red(monkeypatch, capsys, retry_codes, expect_raise, expect_retried, tmp_path):
    """A file that died because the same row was already there is re-run alone; one that fails alone stays red.

    the marker files cannot predict a file that builds a payroll run through a helper, so the fallback
    is by execution. A real failure must never be hidden by it.
    """
    from scripts import run_ci_suite as runner
    real_workflow_files = runner.workflow_files
    monkeypatch.setattr(runner, "workflow_files", lambda root: real_workflow_files(REPO_ROOT))
    real_assignments = runner.assignments
    monkeypatch.setattr(runner, "assignments", lambda root: real_assignments(REPO_ROOT))
    real_retryable = runner.retryable_files
    monkeypatch.setattr(runner, "retryable_files", lambda root, files: real_retryable(REPO_ROOT, files))
    import psycopg, subprocess, pytest as pytest_module
    from types import SimpleNamespace
    calls, init_calls = [], []
    class Cursor:
        def fetchone(self): return None
    class Connection:
        def __enter__(self): return self
        def __exit__(self,*_): pass
        def execute(self,query,params=None): return Cursor()
    monkeypatch.setattr(psycopg,'connect',lambda *a,**k:Connection())
    monkeypatch.setenv('DATABASE_URL','postgresql+psycopg://synthetic@127.0.0.1/hotel_test')
    # Real tracked files: a retry only happens for a file that exists in the tree, and a stub name that is not there
    # would be skipped instead of retried (15 Dec 2026).
    pending_retries = ['tests/test_roles.py','tests/test_audit_viewer.py']
    collided = []
    def fake_run(args,**kw):
        if args[2:3] == ['pytest']:
            files = list(args[4:])
            if pending_retries and files == [pending_retries[0]]:
                calls.append(files)
                pending_retries.pop(0)
                return SimpleNamespace(returncode=retry_codes[len(calls)-1],stdout='',stderr='')
            if not collided:
                collided.append(files)
                raise subprocess.CalledProcessError(1,args,output=(
                    'FAILED tests/test_roles.py::test_one\nFAILED tests/test_audit_viewer.py::test_two\n'
                    'duplicate key value violates unique constraint "uq_payroll_runs_period_start"\n'))
            return SimpleNamespace(returncode=0,stdout='',stderr='')
        init_calls.append(args)
        return None
    monkeypatch.setattr(runner, 'run_killing_the_whole_tree',fake_run)
    if expect_raise:
        with pytest_module.raises(RuntimeError,match='CI suite failed in sessions: synthetic_leave_ci:1'):
            runner.main(tmp_path)
    else:
        runner.main(tmp_path)
    captured = capsys.readouterr()
    assert f'{expect_retried} isolated on retry' in captured.out, captured.out[-400:]
    if expect_raise:
        assert 'files still failing alone: tests/test_audit_viewer.py' in captured.err, "the real failure is named"
    # The retried files each ran alone, one per fresh database.
    assert calls == [['tests/test_roles.py'],['tests/test_audit_viewer.py']]


def test_linux_six_sessions_preserve_exact_tracked_inventory_and_cycle(monkeypatch):
    from scripts import run_ci_suite as runner
    import subprocess
    root=WORKFLOW.parents[2]
    tracked=subprocess.check_output(['git','-C',str(root),'ls-files','tests'],text=True).splitlines()
    expected=sorted(f for f in tracked if Path(f).name.startswith('test_') and f.endswith('.py') and f not in runner.CYCLE_FILES)
    groups=runner.linux_chunks(expected)
    assert len(groups)==runner.LINUX_CHUNKS==6 and all(groups)
    assert [f for g in groups for f in g]==expected
    assert len(set(f for g in groups for f in g))==len(expected)
    monkeypatch.setattr(runner.sys,'platform','linux')
    assert runner.session_groups(expected)==groups
    cycle=sorted(runner.CYCLE_FILES)
    assert runner.session_groups(cycle)==[cycle]


def test_windows_partition_unchanged_and_linux_weights_not_used(monkeypatch):
    from scripts import run_ci_suite as runner
    files=runner.assignments(WORKFLOW.parents[2])[0][1]
    monkeypatch.setattr(runner.sys,'platform','win32')
    monkeypatch.setattr(runner,'linux_chunks',lambda *_: (_ for _ in ()).throw(AssertionError('Linux profile on Windows')))
    assert runner.session_groups(files)==runner.chunks(files)


def test_linux_unknown_files_retained_with_planning_default():
    from scripts import run_ci_suite as runner
    files=[f'tests/test_future_{i}.py' for i in range(35)]
    assert [f for g in runner.linux_chunks(files) for f in g]==files


def test_linux_plan_refuses_a_map_that_cannot_fit_the_cap(monkeypatch, tmp_path):
    import json
    import pytest
    from scripts import run_ci_suite as runner
    files=[f'tests/test_big_{i}.py' for i in range(40)]
    bad=tmp_path/'ci_linux_seconds.json'
    bad.write_text(json.dumps({'seconds':{f:300 for f in files}}),encoding='utf-8')
    monkeypatch.setattr(runner,'LINUX_TIMING_FILE',bad)
    with pytest.raises(RuntimeError,match=f'does not fit the {runner.SESSION_TIMEOUT}s session cap'):
        runner.linux_chunks(files)


def test_linux_cap_must_fit_the_job_ceiling(monkeypatch):
    import pytest
    from scripts import run_ci_suite as runner
    # Six sessions fit the ceiling at the 1,500 s cap; seven would not (7*1500+600 = 11,100 > 9,600).
    monkeypatch.setattr(runner,'LINUX_CHUNKS',7)
    with pytest.raises(RuntimeError,match='does not fit the Linux job ceiling'):
        runner.linux_chunks([f'tests/test_x_{i}.py' for i in range(40)])


def test_every_migration_downgrade_does_real_work_or_refuses_by_name():
    """reviewer3, L16: a bare `pass` downgrade reports success and changes nothing, so `alembic downgrade` says the
    step back happened when it did not. Every revision either writes a real downgrade or raises NotImplementedError
    whose message names its own revision id, so the refusal is unambiguous."""
    import ast
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    offenders = []
    for path in sorted((root / "alembic" / "versions").glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        revision = None
        downgrade = None
        for node in tree.body:
            if isinstance(node, ast.Assign) and any(getattr(t, "id", "") == "revision" for t in node.targets):
                revision = ast.literal_eval(node.value)
            if isinstance(node, ast.FunctionDef) and node.name == "downgrade":
                downgrade = node
        if downgrade is None:
            offenders.append((path.name, "no downgrade function"))
            continue
        body = [n for n in downgrade.body if not (isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant)
                                                  and isinstance(n.value.value, str))]
        if len(body) == 1 and isinstance(body[0], ast.Pass):
            offenders.append((path.name, "bare pass"))
        elif body and isinstance(body[0], ast.Raise) and isinstance(body[0].exc, ast.Call) \
                and getattr(body[0].exc.func, "id", "") == "NotImplementedError":
            message = body[0].exc.args[0].value if body[0].exc.args and isinstance(body[0].exc.args[0], ast.Constant) else ""
            if not revision or revision not in message:
                offenders.append((path.name, "the refusal does not name the revision"))
    assert offenders == [], offenders


def test_the_full_suite_runner_gives_the_leave_files_databases_named_for_them():
    """Seventeen red leave tests were the synthetic-database guard, not defects: the generic runner used one
    test_full_* database for everything, so the guard refused and twelve assertions passed falsely because they expect
    ValueError and the guard raised one (triage, 9 Dec 2026). The guard stays strict; the runner gives each group a
    database named for it and prints the name it actually used."""
    root = WORKFLOW.parents[2]
    script = (root / 'scripts/run_full_suite.sh').read_text(encoding='utf-8')
    assert 'synthetic_leave_full_' in script and 'synthetic_cycle_full_' in script
    assert 'CYCLE_FILE="tests/test_return_register_cycle.py"' in script
    assert '"${MAIN_ARGS[@]}" --ignore="${CYCLE_FILE}"' in script
    assert script.count('suite-database-proof') >= 3
    # The names above are the fix, not a looser guard.
    assert "startswith('synthetic_leave_')" in (root / 'app/leave_synthetic_transition.py').read_text(encoding='utf-8')
    assert "startswith('synthetic_cycle_')" in (root / 'app/leave_synthetic_register.py').read_text(encoding='utf-8')


class _FakeDatabase:
    """Only what the synthetic guards read: the bind's dialect and the database name."""

    def __init__(self, name):
        from types import SimpleNamespace
        self.new = self.dirty = self.deleted = False
        self._bind = SimpleNamespace(dialect=SimpleNamespace(name='sqlite'),
                                     url=SimpleNamespace(database=name))

    def get_bind(self):
        return self._bind


@pytest.mark.parametrize('database,app_env,enabled', [
    ('hotel_hr_payroll', 'test', True),             # a real hotel database name
    ('synthetic_leave_probe', 'production', True),  # the right name in a production environment
    ('synthetic_leave_probe', 'test', False),       # the right name with the flag off
])
def test_the_synthetic_transition_guard_refuses_by_behaviour(monkeypatch, database, app_env, enabled):
    """The guard was pinned by text: a test asserted the file contains startswith('synthetic_leave_'), so an added
    `or os.environ.get('ALLOW_ANY_DB')` kept that test green while opening the guard on a real hotel database
    (independent reviewer, 9 Dec 2026). This calls the guard and watches it refuse."""
    # The module's own settings object, not app.config's: a reload of app.config replaces the object the module
    # imported, so patching the reloaded one left the guard on its old settings and the test failed only when
    # test_routes_security ran first in the same process (15 Dec 2026).
    from app import leave_synthetic_transition as module
    monkeypatch.setattr(module.settings, 'app_env', app_env)
    monkeypatch.setattr(module.settings, 'leave_synthetic_transition_enabled', enabled)
    with pytest.raises(ValueError, match='Local synthetic transition is disabled'):
        module._synthetic(_FakeDatabase(database))


def test_the_synthetic_transition_guard_allows_the_synthetic_name_it_names(monkeypatch):
    from app import leave_synthetic_transition as module
    monkeypatch.setattr(module.settings, 'app_env', 'test')
    monkeypatch.setattr(module.settings, 'leave_synthetic_transition_enabled', True)
    assert module._synthetic(_FakeDatabase('synthetic_leave_probe')) is None


@pytest.mark.parametrize('database,app_env,enabled', [
    ('hotel_hr_payroll', 'test', True),
    ('synthetic_cycle_probe', 'production', True),
    ('synthetic_cycle_probe', 'test', False),
])
def test_the_synthetic_register_guard_refuses_by_behaviour(monkeypatch, database, app_env, enabled):
    from app import leave_synthetic_register as guard
    monkeypatch.setattr(guard.settings, 'app_env', app_env)
    monkeypatch.setattr(guard.settings, 'leave_synthetic_register_enabled', enabled)
    with pytest.raises(ValueError, match='Local synthetic register bridge disabled'):
        guard.consume_synthetic_register(_FakeDatabase(database), operation_id='0' * 64, comparison_id=1,
                                   employee_id=1, reviewed_digest='0' * 64, human_confirmed=True,
                                   reason='synthetic guard probe')


def test_the_synthetic_register_guard_lets_the_synthetic_name_through(monkeypatch):
    """Control: the same call on the name the guard names gets past the guard, whatever stops it afterwards."""
    # The module's own settings object, not app.config's: test_routes_security reloads app.config, and a module that
    # did `from app.config import settings` keeps the object it imported, so patching the reloaded one changed nothing
    # and this test failed only when that file ran first in the same process (15 Dec 2026).
    from app import leave_synthetic_register as guard
    consume_synthetic_register = guard.consume_synthetic_register
    monkeypatch.setattr(guard.settings, 'app_env', 'test')
    monkeypatch.setattr(guard.settings, 'leave_synthetic_register_enabled', True)
    with pytest.raises(Exception) as caught:
        consume_synthetic_register(_FakeDatabase('synthetic_cycle_probe'), operation_id='0' * 64, comparison_id=1,
                                   employee_id=1, reviewed_digest='0' * 64, human_confirmed=True,
                                   reason='synthetic guard probe')
    assert 'synthetic register bridge disabled' not in str(caught.value)


def test_each_job_ci_group_carries_the_event_name_and_the_shard():
    """A push and a manual dispatch on the same sha must not share a group: the dispatch cancelled the push's
    shards on cf5f1670 (measured 11:51:02-07 against 11:51:04; 10 Dec 2026). The shard stays in the
    windows group so the shards do not cancel each other, and no sha is dropped."""
    source = WORKFLOW.read_text(encoding="utf-8")
    pytest_group = source.split('      group: ${{ github.workflow }}-${{ github.ref }}-pytest-', 1)[1].split('\n', 1)[0]
    windows_group = source.split('      group: ${{ github.workflow }}-${{ github.ref }}-windows-', 1)[1].split('\n', 1)[0]
    assert pytest_group == '${{ github.sha }}-${{ github.event_name }}'
    assert windows_group == '${{ matrix.shard }}-${{ github.sha }}-${{ github.event_name }}'


def test_linux_plan_refuses_a_tracked_file_with_no_measured_weight(monkeypatch, tmp_path):
    """Review, 10 Dec 2026: two tracked test files were missing from the map, took the 30 s default, and the plan
    distributed itself lopsided instead of refusing before the sessions ran. A file that exists in the repo and has
    no weight refuses the plan by name; a name that is not a repo file still gets the planning default."""
    import json
    import pytest
    from scripts import run_ci_suite as runner
    real='tests/test_ci_source_contract.py'
    files=[real]+[f'tests/test_future_{i}.py' for i in range(35)]
    thin=tmp_path/'ci_linux_seconds.json'
    thin.write_text(json.dumps({'seconds':{f:5 for f in files if f!=real}}),encoding='utf-8')
    monkeypatch.setattr(runner,'LINUX_TIMING_FILE',thin)
    with pytest.raises(RuntimeError,match='no measured weight for 1 tracked test file'):
        runner.linux_chunks(files)


def test_both_jobs_run_both_i18n_gates():
    """A gate that exists and never runs is not a gate: `scripts/i18n_backend_audit.py` was written, was green by eye,
    and was not in the workflow at all, so five audit action codes with no label would have reached the hotel machine's
    audit screen as the bare code (found 10 Dec 2026)."""
    source = WORKFLOW.read_text(encoding="utf-8")
    linux = source.split('  test:', 1)[1].split('  windows:', 1)[0]
    windows = source.split('  windows:', 1)[1]
    for job in (linux, windows):
        assert 'python scripts/i18n_audit.py --check' in job
        assert 'python scripts/i18n_backend_audit.py --check' in job
        assert 'python scripts/i18n_runtime_gate.py --check' in job


WINDOWS_COMPATIBILITY = WORKFLOW.parents[0] / 'windows-runtime-compatibility.yml'


def test_the_windows_compatibility_job_runs_the_corrupt_case_it_pins():
    """The probe takes --corrupt-source, but a flag nobody passes measures nothing: the job ran only the healthy
    workbooks while the corrupt fixture and its pin sat unused (review, 11 Dec 2026)."""
    text = WINDOWS_COMPATIBILITY.read_text(encoding='utf-8')
    assert '"$root/probe.py"' in text
    assert "'--corrupt-source', \"$root/fixtures/corrupt_sheet.xlsx\"" in text
    assert '@corrupt' in text
    # The hotel machine has lxml and this venv does not, so the job runs both and prints both refusals.
    assert '--only-binary=:all: lxml==6.2.1' in text
    assert text.count(' @corrupt\n') == 2          # the two probe calls: before lxml is installed, and after


def test_the_windows_compatibility_job_runs_when_what_it_reads_changes():
    """A paths trigger that names only the workflow file never starts the job that reads the fixtures."""
    text = WINDOWS_COMPATIBILITY.read_text(encoding='utf-8')
    assert "'verification/windows_runtime_compatibility/**'" in text
    assert '.github/workflows/windows-runtime-compatibility.yml' in text


def test_every_green_session_prints_its_own_totals():
    """A green session used to print its file count and nothing else, so no readable number existed on success.

    The line is read from pytest's own summary and decides nothing: the session has already passed by the time it
    prints. This pins the parser and the shape of the line (11 Dec 2026).
    """
    from scripts.run_ci_suite import session_totals, session_totals_line

    counts = session_totals("===== 12 passed, 2 skipped, 1 warning in 3.42s =====")
    assert counts == {"passed": 12, "skipped": 2, "failed": 0, "errors": 0}
    line = session_totals_line("payroll", 3, 7, 4, "===== 40 passed, 1 skipped in 9.10s =====")
    assert line == "  session 3/7 totals: 4 file(s), 40 passed, 1 skipped, 0 failed, 0 error(s)"
    assert session_totals("===== 2 failed, 10 passed in 4.00s =====")["failed"] == 2
    assert session_totals("===== no tests ran in 0.01s =====")["passed"] == 0


def test_the_certificate_wording_runs_only_when_the_money_wording_changes():
    """The PostgreSQL file that carries the certificate wording is conditional, and the condition is the point.

    It caught a real mismatch on 11 Dec 2026, so it must run when the money words or the papers that print them move.
    On a commit that only touches a template it costs two minutes and proves nothing, so it is skipped - and a gate
    that cannot see the diff runs it rather than skipping it.
    """
    from scripts import prepush_pg_run

    target = 'tests/test_payroll_allowances_pg.py'
    for money in ('app/salary_words.py', 'app/salary_certificate.py', 'app/salary_certificate_text.py',
                  'app/payslip.py', 'app/forms_advance.py'):
        assert target in prepush_pg_run.files([money]), money
    assert target not in prepush_pg_run.files(['app/templates/payroll.html'])
    assert target in prepush_pg_run.files(None), (
        'without the changed list the conditional file must run, not vanish')


def test_a_file_named_in_output_that_is_not_in_the_tree_is_not_retried(tmp_path):
    """The retry list comes from pytest's output, and output is not proof the file exists."""
    from scripts import run_ci_suite as runner
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_real.py").write_text("def test_one():\n    pass\n", encoding="utf-8")
    present, missing = runner.retryable_files(tmp_path, ["tests/test_real.py", "tests/a.py"])
    assert present == ["tests/test_real.py"] and missing == ["tests/a.py"]


def test_a_test_name_in_the_progress_log_never_clears_a_session_failure(monkeypatch, tmp_path):
    """A marker's words inside a test's own name must not turn a red session into a recovery.

    The progress log carries the ID of every test that starts, and one of them is "Advance installment schedule already
    exists with a different count." - the words of a collision marker. The log was appended to the session output before
    the marker was looked for, so a session that failed with no FAILED line in it was "retried" with zero files,
    reported as recovered, and the run finished green (15 Dec 2026, Windows shard 2: DID NOT RAISE).
    """
    from scripts import run_ci_suite as runner
    import psycopg, subprocess, sys
    monkeypatch.setattr(sys, 'platform', 'linux')
    commands = []
    class Cursor:
        def fetchone(self): return None
    class Connection:
        def __enter__(self): return self
        def __exit__(self, *_): pass
        def execute(self, query, params=None): return Cursor()
    monkeypatch.setattr(psycopg, 'connect', lambda *a, **k: Connection())
    monkeypatch.setenv('DATABASE_URL', 'postgresql+psycopg://synthetic@127.0.0.1/hotel_test')
    def run(args, **kw):
        commands.append((args, kw))
        if args[2:3] == ['pytest'] and len([x for x, _ in commands if x[2:3] == ['pytest']]) == 1:
            raise subprocess.CalledProcessError(1, args)
    # A session name of this test's own: the runner writes ci-session-<name>-<n>.log and ci-progress-<name>-<n>.log in
    # the repository root, and a test that reuses a real session's name writes its fake failure into the file a real
    # session reads. On the Windows runner that is exactly what happened: the fake FAILED line named a real test file, the
    # runner treated it as a collision, retried that file alone and reported it red (15 Dec 2026).
    real_assignments = runner.assignments
    real_workflow_files = runner.workflow_files
    monkeypatch.setattr(runner, 'assignments', lambda root: [('contract_probe_ci', real_assignments(REPO_ROOT)[0][1])])
    monkeypatch.setattr(runner, 'workflow_files', lambda root: real_workflow_files(REPO_ROOT))
    monkeypatch.setattr(runner, 'run_killing_the_whole_tree', run)
    root = WORKFLOW.parents[2]
    progress = root / 'ci-progress-contract_probe_ci-1.log'
    try:
        progress.write_text('START tests/test_ai_error_display.py::test_each_mapped_reason_is_single_language_in_each_ui_'
                            'language[An identical active financial action already exists.] 10:00:00\n', encoding='utf-8')
        with pytest.raises(RuntimeError, match='CI suite failed in sessions: contract_probe_ci:1'):
            runner.main(tmp_path)
    finally:
        progress.unlink(missing_ok=True)


def test_a_marker_in_a_test_name_does_not_clear_a_failure_that_names_a_file(monkeypatch, tmp_path):
    """The other half: a real failing file is named, the marker's words are also a test's name, and the retry still fails.

    The session log says which file failed; the progress log says a test whose name carries a marker started. The retry
    must run the named file and, when it fails alone too, keep the session red with that file's name.
    """
    from scripts import run_ci_suite as runner
    import psycopg, subprocess, sys
    monkeypatch.setattr(sys, 'platform', 'linux')
    commands = []
    class Cursor:
        def fetchone(self): return None
    class Connection:
        def __enter__(self): return self
        def __exit__(self, *_): pass
        def execute(self, query, params=None): return Cursor()
    monkeypatch.setattr(psycopg, 'connect', lambda *a, **k: Connection())
    monkeypatch.setenv('DATABASE_URL', 'postgresql+psycopg://synthetic@127.0.0.1/hotel_test')
    failing = 'tests/test_absence_weight_accrual.py::test_no_weight_gives_the_same_preview_as_before'
    # The session logs go to a temporary root, so a file is not "in the tree" there; the retry must still be attempted for
    # the file the session log named.
    monkeypatch.setattr(runner, 'retryable_files', lambda root, files: (list(files), []))
    class Retried:
        returncode = 1
        stdout = (f'FAILED {failing}\n'
                  'E   psycopg.errors.UniqueViolation: duplicate key value violates unique constraint "uq_x"\n')
        stderr = ''
    def run(args, **kw):
        commands.append((args, kw))
        if args[2:3] != ['pytest']:
            return None
        if kw.get('capture'):
            return Retried()          # the retry runs the file alone, and it fails alone too
        handle = kw.get('stdout_handle')
        if handle is not None:
            handle.write(f'FAILED {failing}\n')
            handle.write('E   psycopg.errors.UniqueViolation: duplicate key value violates unique constraint "uq_x"\n')
        if len([x for x, _ in commands if x[2:3] == ['pytest']]) == 1:
            raise subprocess.CalledProcessError(1, args)
        return None
    # A session name of this test's own: the runner writes ci-session-<name>-<n>.log and ci-progress-<name>-<n>.log in
    # the repository root, and a test that reuses a real session's name writes its fake failure into the file a real
    # session reads. On the Windows runner that is exactly what happened: the fake FAILED line named a real test file, the
    # runner treated it as a collision, retried that file alone and reported it red (15 Dec 2026).
    real_assignments = runner.assignments
    real_workflow_files = runner.workflow_files
    monkeypatch.setattr(runner, 'assignments', lambda root: [('contract_probe_ci', real_assignments(REPO_ROOT)[0][1])])
    monkeypatch.setattr(runner, 'workflow_files', lambda root: real_workflow_files(REPO_ROOT))
    monkeypatch.setattr(runner, 'run_killing_the_whole_tree', run)
    root = WORKFLOW.parents[2]
    progress = root / 'ci-progress-contract_probe_ci-1.log'
    try:
        progress.write_text('START tests/test_ai_error_display.py::test_each_mapped_reason_is_single_language_in_each_ui_'
                            'language[An identical active financial action already exists.] 10:00:00\n', encoding='utf-8')
        with pytest.raises(RuntimeError, match='CI suite failed in sessions: contract_probe_ci:1'):
            runner.main(tmp_path)
    finally:
        progress.unlink(missing_ok=True)
    # The named file was retried alone, and its own failure is what the session reported.
    retried = [c for c, _ in commands
               if c[2:3] == ['pytest'] and any(failing.startswith(path) for path in c[4:])]
    assert len(retried) >= 2, 'the file named in the session log was never retried alone'


def test_the_stall_watchdog_never_sleeps_through_a_patched_time_sleep():
    """The watchdog watched nothing while it spun.

    It waited with `time.sleep(5)`, and tests patch `time.sleep` to record or skip the login delay - a global patch, so
    the watchdog's own sleep became the recorder's lambda, the loop spun with no pause, held the GIL, starved the test it
    was watching, and ended the process at its own exit code 97. The Windows shard printed "HANG ... after 300s" and a
    session that had nothing wrong with it died (15 Dec 2026).
    """
    import inspect
    from tests import conftest

    source = inspect.getsource(conftest._watch_for_a_stalled_test)
    assert 'time.sleep' not in source, 'the watchdog sleeps through a patched time.sleep and spins instead of waiting'
    assert '_STALL_WATCH_TICK.wait' in source


def test_driving_the_runner_never_touches_a_session_log_in_the_repository_root(monkeypatch, tmp_path):
    """The runner's own logs are the evidence a killed session leaves behind, and a test must not erase them.

    The runner opens `root/ci-session-<name>-<n>.log` for writing. With the default root, driving `main()` from a test
    truncated the log of the session running in CI at that moment (a 17-byte line became a 0-byte file, measured
    15 Dec 2026) and left twelve `ci-session-*`/`ci-progress-*` files in the tree. This pins the behaviour: with a root of
    its own, a full run writes inside that root and leaves the repository root's files exactly as they were.
    """
    from scripts import run_ci_suite as runner
    import psycopg, subprocess, sys

    monkeypatch.setattr(sys, 'platform', 'linux')
    monkeypatch.setattr(psycopg, 'connect', lambda *a, **k: type('C', (), {
        '__enter__': lambda self: self, '__exit__': lambda self, *_: None,
        'execute': lambda self, *a, **k: type('Cur', (), {'fetchone': lambda self: None})()})())
    monkeypatch.setenv('DATABASE_URL', 'postgresql+psycopg://synthetic@127.0.0.1/hotel_test')
    monkeypatch.setattr(runner, 'run_killing_the_whole_tree', lambda args, **kw: None)
    real_assignments = runner.assignments
    monkeypatch.setattr(runner, 'assignments', lambda root: [('probe_ci', real_assignments(REPO_ROOT)[0][1])])

    sentinel = REPO_ROOT / 'ci-session-synthetic_leave_ci-1.log'
    before = sentinel.read_bytes() if sentinel.exists() else None
    repo_logs = {p.name for p in REPO_ROOT.glob('ci-*.log')}

    runner.main(tmp_path)

    after = sentinel.read_bytes() if sentinel.exists() else None
    assert after == before, 'the runner truncated or rewrote a session log in the repository root'
    assert {p.name for p in REPO_ROOT.glob('ci-*.log')} == repo_logs, 'the run left new log files in the repository root'
    assert list(tmp_path.glob('ci-session-*.log')), 'the run wrote its session logs nowhere'


def _process_is_alive(pid):
    """True while the process exists, on both platforms: the kill must be observed, not only printed."""
    import os
    import subprocess as sp
    import sys
    if sys.platform == 'win32':
        listed = sp.run(['tasklist', '/FI', f'PID eq {pid}', '/NH'], capture_output=True, text=True)
        return str(pid) in (listed.stdout or '')
    # A zombie is dead: it has been killed and only its parent has not reaped it yet. os.kill(pid, 0) succeeds for a
    # zombie, which is why these two tests were red on 5053855e while the grandchild sat in state Z under pid 1.
    try:
        with open(f'/proc/{pid}/stat', encoding='utf-8', errors='replace') as handle:
            state = handle.read().rsplit(')', 1)[1].split()[0]
        return state != 'Z'
    except FileNotFoundError:
        return False
    except (OSError, IndexError):
        pass
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def test_a_hung_step_is_killed_with_its_whole_tree(monkeypatch, tmp_path):
    """A step that starts its own child must not be able to keep the runner waiting, on Windows too.

    `subprocess.run(timeout=...)` kills the process it started and then waits on the pipes. A migration child that started
    workers of its own keeps those pipes open and the wait never returns: the Windows shard sat on one migration for two
    and a half hours past its 120 s timeout, with the log silent (job 152810509841, 15 Dec 2026). The hang was on Windows,
    so this runs there as well: the grandchild is spawned for real, the timeout fires, and the test then asks the system
    whether that grandchild still exists. A `taskkill /T /F` that only looked right would leave it alive and fail here.
    """
    import os
    import subprocess as sp
    import sys
    import time

    from scripts import run_ci_suite as runner

    printed = []
    monkeypatch.setattr(runner, 'print', lambda *a, **k: printed.append(' '.join(str(x) for x in a)), raising=False)
    pid_file = tmp_path / 'grandchild.pid'
    script = ('import subprocess, sys, time\n'
              'child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])\n'
              f'open(r"{pid_file}", "w").write(str(child.pid))\n'
              'time.sleep(120)\n')
    with pytest.raises(sp.TimeoutExpired):
        runner.run_killing_the_whole_tree([sys.executable, '-c', script], cwd=tmp_path, env=dict(os.environ), timeout=3,
                                          label='probe')
    text = '\n'.join(printed)
    assert 'pid ' in text, text
    assert 'killing the whole tree' in text, text
    assert 'kill result' in text, text
    grandchild = int(pid_file.read_text().strip())
    deadline = time.time() + 20
    while time.time() < deadline and _process_is_alive(grandchild):
        time.sleep(0.25)
    assert not _process_is_alive(grandchild), f'the grandchild {grandchild} outlived the tree kill'


def test_a_grandchild_that_left_the_group_cannot_hold_the_wait(monkeypatch, tmp_path):
    """The cap passed without an exception because the wait still depended on end-of-file.

    The first helper killed the process group and then waited for the pipes to close. A descendant that left the group
    keeps them open, so the wait never returned: a Windows shard sat two and a half hours past a 120 s timeout and a Linux
    job thirteen minutes and forty seconds past one, both with no named failure. This test reproduces that shape - a
    grandchild in its own session, holding the output, asleep - and pins the bound: the helper raises within the cap plus
    five seconds, and the grandchild is dead.
    """
    import os
    import subprocess as sp
    import sys
    import time

    from scripts import run_ci_suite as runner

    printed = []
    monkeypatch.setattr(runner, 'print', lambda *a, **k: printed.append(' '.join(str(x) for x in a)), raising=False)
    pid_file = tmp_path / 'escaped.pid'
    script = ('import subprocess, sys, time\n'
              'child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"], start_new_session=True)\n'
              f'open(r"{pid_file}", "w").write(str(child.pid))\n'
              'time.sleep(120)\n')
    started = time.monotonic()
    with pytest.raises(sp.TimeoutExpired):
        runner.run_killing_the_whole_tree([sys.executable, '-c', script], cwd=tmp_path, env=dict(os.environ),
                                          timeout=3, capture=True, label='probe')
    elapsed = time.monotonic() - started
    assert elapsed < 8, f'the helper took {elapsed:.1f}s past a 3s cap: the wait still depends on the pipes'
    escaped = int(pid_file.read_text().strip())
    deadline = time.time() + 10
    while time.time() < deadline and _process_is_alive(escaped):
        time.sleep(0.25)
    assert not _process_is_alive(escaped), f'the grandchild {escaped} outlived the tree kill'
    text = '\n'.join(printed)
    assert 'tree before the kill' in text and 'kill result' in text, text


def test_the_session_cap_is_the_runners_and_reaches_the_child(monkeypatch):
    """The cap has to be the runner's own: the tests inside a hung session never start, so they cannot enforce it."""
    from scripts import run_ci_suite as runner
    import inspect

    source = inspect.getsource(runner)
    assert 'timeout=SESSION_TIMEOUT' in source, 'the test step is not driven at the session cap'
    assert "PYTHONFAULTHANDLER='1'" in source, 'a hung child must print where it hangs'
    assert 'run_killing_the_whole_tree' in source.split('def run_killing_the_whole_tree')[1]
    # And the cap itself is still the one the acceptance journey agreed.
    assert runner.SESSION_TIMEOUT == 1500


def test_the_fixed_cost_before_a_first_test_is_never_a_day(monkeypatch):
    """A stale progress file made the runner print 86,394 s before a session's first test, which is a day."""
    from scripts import run_ci_suite as runner

    # An old START line, a day behind this clock, reads as negative and must not be turned into 86,400 s.
    assert runner.fixed_cost_seconds(100, 'START tests/test_x.py::test_y 23:59:00') is None
    assert runner.fixed_cost_seconds(100, '') is None
    # A real session: the START line is 30 s after the clock was read.
    assert runner.fixed_cost_seconds(10 * 3600, 'START tests/test_x.py::test_y 10:00:30') == 30


def test_a_retry_that_fails_alone_stays_red(monkeypatch, tmp_path):
    """The retry's result was built with exit code 0 whatever the child said, so a file that failed alone counted as a
    pass: a red session printed "recovered after retry" and went on (measured on 5053855e, 15 Dec 2026)."""
    import subprocess as sp

    import psycopg
    from sqlalchemy.engine import make_url

    from scripts import run_ci_suite as runner

    class Connection:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def execute(self, *_a, **_k):
            return None

    monkeypatch.setattr(psycopg, 'connect', lambda *a, **k: Connection())
    failing = tmp_path / 'tests' / 'probe_failing.py'
    failing.parent.mkdir()
    failing.write_text('def test_this_file_fails():\n    assert False\n', encoding='utf-8')
    real = runner.run_killing_the_whole_tree

    def only_pytest(args, **kwargs):
        if args[-1] == 'scripts.initialize_database':
            return sp.CompletedProcess(args, 0, None, None)
        return real(args, **kwargs)

    monkeypatch.setattr(runner, 'run_killing_the_whole_tree', only_pytest)
    url = make_url('postgresql+psycopg://postgres@127.0.0.1/hotel_test')
    created = []
    passed, still_failing = runner.retry_alone(tmp_path, url, 'hotel_test', ['tests/probe_failing.py'], created,
                                               'postgresql://postgres@127.0.0.1/postgres')
    assert passed == [], 'a file that fails alone was reported as passing'
    assert still_failing == ['tests/probe_failing.py'], still_failing


def _drive_one_session(monkeypatch, tmp_path, run):
    """Drive main() over one session of the contract group with a stand-in for the child."""
    import psycopg

    from scripts import run_ci_suite as runner

    class Cursor:
        def fetchone(self):
            return None

    class Connection:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def execute(self, *_a, **_k):
            return Cursor()

    monkeypatch.setattr(psycopg, 'connect', lambda *a, **k: Connection())
    monkeypatch.setenv('DATABASE_URL', 'postgresql+psycopg://synthetic@127.0.0.1/hotel_test')
    real_assignments = runner.assignments
    real_workflow_files = runner.workflow_files
    monkeypatch.setattr(runner, 'assignments', lambda root: [('contract_probe_ci', real_assignments(REPO_ROOT)[0][1])])
    monkeypatch.setattr(runner, 'workflow_files', lambda root: real_workflow_files(REPO_ROOT))
    monkeypatch.setattr(runner, 'run_killing_the_whole_tree', run)
    return runner


def test_a_session_killed_at_the_cap_is_a_named_failure_and_is_never_retried(monkeypatch, tmp_path, capsys):
    """A session that hit the cap had its last part never run. It was reported as recovered after a retry over an empty
    failed list, so the head went green with a tenth of the session missing (70aeba8d, run 49464048738, 15 Dec 2026)."""
    import subprocess as sp

    runner = _drive_one_session(monkeypatch, tmp_path, None)
    calls = []

    def run(args, **kwargs):
        calls.append(args)
        handle = kwargs.get('stdout_handle')
        if handle is not None:
            handle.write('START tests/test_absence_weight_accrual.py::test_x 10:00:00\n')
            raise sp.TimeoutExpired(args, kwargs.get('timeout'))
        return sp.CompletedProcess(args, 0, None, None)

    monkeypatch.setattr(runner, 'run_killing_the_whole_tree', run)
    with pytest.raises(RuntimeError, match='CI suite failed in sessions: contract_probe_ci:1'):
        runner.main(tmp_path)
    printed = capsys.readouterr()
    assert 'killed at the 1500s cap' in printed.err + printed.out, printed
    assert 'tests/test_absence_weight_accrual.py' in printed.err + printed.out, printed
    assert 'recovered after retry' not in printed.out + printed.err, 'a capped session was reported as recovered'


def test_a_session_with_no_pytest_summary_line_is_a_named_failure(monkeypatch, tmp_path, capsys):
    """pytest's closing summary is the only line that says a run finished; a log that stops before it is not a pass."""
    import subprocess as sp

    runner = _drive_one_session(monkeypatch, tmp_path, None)

    def run(args, **kwargs):
        handle = kwargs.get('stdout_handle')
        if handle is not None:
            handle.write('START tests/test_absence_weight_accrual.py::test_x 10:00:00\n')
            return sp.CompletedProcess(args, 0, None, None)
        return sp.CompletedProcess(args, 0, None, None)

    monkeypatch.setattr(runner, 'run_killing_the_whole_tree', run)
    with pytest.raises(RuntimeError, match='CI suite failed in sessions: contract_probe_ci:1'):
        runner.main(tmp_path)
    printed = capsys.readouterr()
    assert 'without a pytest summary line' in printed.err + printed.out, printed


def test_a_retry_killed_at_its_cap_is_a_named_session_failure(monkeypatch, tmp_path, capsys):
    """The retry's cap used to escape as a traceback from inside main()'s own except branch: red either way, but the log
    lost the session's name and the file, which is the one thing needed when something fails (16 Dec 2026)."""
    import subprocess as sp

    runner = _drive_one_session(monkeypatch, tmp_path, None)

    def run(args, **kwargs):
        handle = kwargs.get('stdout_handle')
        if handle is not None:
            handle.write('FAILED tests/test_absence_weight_accrual.py::test_x\n'
                         'E   psycopg.errors.UniqueViolation: duplicate key value violates unique constraint "uq_x"\n')
            raise sp.CalledProcessError(1, args)
        if args[-1] == 'scripts.initialize_database':
            return sp.CompletedProcess(args, 0, None, None)
        # The retry itself passes the cap.
        raise sp.TimeoutExpired(args, kwargs.get('timeout'))

    monkeypatch.setattr(runner, 'run_killing_the_whole_tree', run)
    # The retry is reached even though the probe root has no such file: the point here is the cap inside the retry.
    monkeypatch.setattr(runner, 'retryable_files', lambda root, files: (list(files), []))
    with pytest.raises(RuntimeError, match='CI suite failed in sessions: contract_probe_ci:1'):
        runner.main(tmp_path)
    printed = capsys.readouterr()
    text = printed.out + printed.err
    assert 'collision retry for tests/test_absence_weight_accrual.py was killed at the' in text, text
    assert 'Traceback' not in text, 'the cap arrived as a traceback instead of a named failure'


def _scratch_database(name):
    import psycopg

    # The server this run talks to, from the environment: a fixed 55432 is this laptop's port, and the Windows job has a
    # server there that wants a password, so both of these checks failed there for the address alone (16 Dec 2026).
    from tests.test_migration_logging import _postgres_server

    base = _postgres_server()
    with psycopg.connect(base + 'postgres', autocommit=True) as db:
        db.execute(f'DROP DATABASE IF EXISTS {name}')
        db.execute(f'CREATE DATABASE {name}')
    return base + name, base + 'postgres'


def test_a_migration_blocked_by_a_lock_names_the_relation_and_the_holder():
    """A migration waiting on another backend's lock waited forever by default, and the log said nothing at all: a Linux
    session sat inside one while the job looked silent (16 Dec 2026). It must now fail inside the lock timeout, naming the
    relation and the pid holding it."""
    import os
    import subprocess as sp
    import sys
    import time

    import psycopg

    dsn, admin = _scratch_database('lock_probe_test')
    try:
        env = dict(os.environ, DATABASE_URL=dsn.replace('postgresql://', 'postgresql+psycopg://'))
        first = sp.run([sys.executable, '-m', 'scripts.initialize_database'], env=env, capture_output=True, text=True)
        assert first.returncode == 0, first.stderr[-400:]
        holder = psycopg.connect(dsn)
        holder.autocommit = False
        holder.execute('LOCK TABLE alembic_version IN ACCESS EXCLUSIVE MODE')
        started = time.monotonic()
        try:
            blocked = sp.run([sys.executable, '-m', 'scripts.initialize_database'],
                             env=dict(env, MIGRATION_LOCK_TIMEOUT_MS='2000'), capture_output=True, text=True)
        finally:
            holder.rollback()
            holder.close()
        elapsed = time.monotonic() - started
        assert blocked.returncode != 0, 'the migration finished while another backend held an exclusive lock'
        assert elapsed < 30, f'the lock timeout took {elapsed:.1f}s'
        message = blocked.stderr.strip().splitlines()[-1]
        assert 'relation alembic_version' in message and 'held by pid' in message, message
    finally:
        with psycopg.connect(admin, autocommit=True) as db:
            db.execute('DROP DATABASE IF EXISTS lock_probe_test')


def test_the_migration_connection_carries_the_lock_and_statement_timeouts():
    """The timeouts have to sit on the connection alembic uses, not on some other connection in the runner.

    The file is read rather than imported: alembic/env.py runs the migration at import time, which is exactly what this
    test must not do. The values it declares are then applied to a real connection and read back from the server.
    """
    import re

    import psycopg

    source = (WORKFLOW.parents[2] / 'alembic/env.py').read_text(encoding='utf-8')
    lock = re.search(r'MIGRATION_LOCK_TIMEOUT_MS", "(\d+)"', source)
    statement = re.search(r'MIGRATION_STATEMENT_TIMEOUT_MS", "(\d+)"', source)
    assert lock and statement, source[:200]
    assert int(lock.group(1)) == 30000 and int(statement.group(1)) == 300000
    assert 'connect_args=MIGRATION_CONNECT_ARGS' in source, 'the engine does not carry the timeouts'
    options = f"-c lock_timeout={lock.group(1)} -c statement_timeout={statement.group(1)}"
    from tests.test_migration_logging import _postgres_server

    with psycopg.connect(_postgres_server() + 'postgres', options=options) as db:
        assert db.execute('SHOW lock_timeout').fetchone()[0] == '30s'
        assert db.execute('SHOW statement_timeout').fetchone()[0] == '5min'


def test_no_two_sessions_share_a_database_and_the_runner_runs_them_one_at_a_time():
    """Isolated sessions are where both real stalls happened. Two of them must never be on the same database at once."""
    from scripts import run_ci_suite as runner

    root = WORKFLOW.parents[2]
    isolated = runner.workflow_files(root)
    databases = []
    for name, files in runner.assignments(root):
        for number, group in enumerate(runner.session_groups(files), 1):
            for database, subset in runner.database_runs(f'{name}_s{number}', group, isolated):
                databases.append(database)
                if subset and subset[0] in isolated:
                    assert database.endswith(f'_a{len(databases)}') or '_a' in database, database
    assert len(databases) == len(set(databases)), 'two sessions share a database name'
    source = (root / 'scripts/run_ci_suite.py').read_text(encoding='utf-8')
    for parallel in ('ThreadPool', 'ProcessPool', 'concurrent.futures', 'multiprocessing'):
        assert parallel not in source, f'{parallel} would run sessions at the same time'


def test_a_failed_migration_fails_the_session_by_name_with_its_reason(monkeypatch, tmp_path, capsys):
    """The whole chain, end to end: a migration that raises the lock error, a helper that returns its exit code, and a
    session failure that names the session, the file it was on and the reason - with no traceback."""
    import subprocess as sp

    # Both shapes: the lock timeout's named error, and a migration that simply exits non-zero.
    for reason in ('ValueError: migration blocked by a lock: relation alembic_version held by pid 4242 '
                   '(idle in transaction); lock_timeout=30000ms',
                   'psycopg.OperationalError: connection to server at "127.0.0.1", port 55432 failed: '
                   'FATAL:  database "synthetic" does not exist'):
        runner = _drive_one_session(monkeypatch, tmp_path, None)

        def run(args, **kwargs):
            if args[-1] == 'scripts.initialize_database':
                return sp.CompletedProcess(args, 1, reason + '\n', None)
            handle = kwargs.get('stdout_handle')
            if handle is not None:
                handle.write('= 1 passed in 0.1s =\n')
            return sp.CompletedProcess(args, 0, None, None)

        monkeypatch.setattr(runner, 'run_killing_the_whole_tree', run)
        with pytest.raises(RuntimeError, match='CI suite failed in sessions: contract_probe_ci:1'):
            runner.main(tmp_path)
        printed = capsys.readouterr()
        text = printed.out + printed.err
        assert 'migration failed with exit 1' in text, text
        assert reason.splitlines()[-1][:60] in text, text
        assert 'Traceback' not in text, 'the migration failure arrived as a traceback instead of a named session failure'

def test_a_session_whose_child_returns_a_non_zero_code_is_a_named_failure(monkeypatch, tmp_path, capsys):
    """The child's exit code is the session's verdict. It stopped being read when the pipe wait was fixed, so a session
    whose files failed printed its totals and the run went on as if it had passed (16 Dec 2026)."""
    import subprocess as sp

    runner = _drive_one_session(monkeypatch, tmp_path, None)

    def run(args, **kwargs):
        handle = kwargs.get('stdout_handle')
        if handle is not None:
            handle.write('FAILED tests/test_absence_weight_accrual.py::test_x - AssertionError: 1 != 2\n'
                         '=================== 1 failed, 12 passed, 1 skipped in 40.00s ===================\n')
            return sp.CompletedProcess(args, 1, None, None)
        return sp.CompletedProcess(args, 0, None, None)

    monkeypatch.setattr(runner, 'run_killing_the_whole_tree', run)
    with pytest.raises(RuntimeError, match='CI suite failed in sessions: contract_probe_ci:1'):
        runner.main(tmp_path)
    printed = capsys.readouterr()
    text = printed.out + printed.err
    assert 'CI session failed: contract_probe_ci 1/' in text, text
    assert 'tests/test_absence_weight_accrual.py' in text, 'the failing file must be named'
    # The failing session prints its own pytest output, so the next reader has the assertion and not just the count.
    assert 'pytest output (last 40 lines)' in text, text
    assert 'AssertionError: 1 != 2' in text, text


def test_a_session_whose_own_totals_count_a_failure_is_a_named_failure(monkeypatch, tmp_path, capsys):
    """A child that returns zero while its own summary counts failures is red too: on 64d9a0be the shard's totals line
    said `2 failed` and the job concluded success (16 Dec 2026)."""
    import subprocess as sp

    runner = _drive_one_session(monkeypatch, tmp_path, None)

    def run(args, **kwargs):
        handle = kwargs.get('stdout_handle')
        if handle is not None:
            handle.write('FAILED tests/test_absence_weight_accrual.py::test_x - AssertionError: 1 != 2\n'
                         '=================== 2 failed, 2037 passed, 21 skipped in 900.00s ===================\n')
            return sp.CompletedProcess(args, 0, None, None)
        return sp.CompletedProcess(args, 0, None, None)

    monkeypatch.setattr(runner, 'run_killing_the_whole_tree', run)
    with pytest.raises(RuntimeError, match='CI suite failed in sessions: contract_probe_ci:1'):
        runner.main(tmp_path)
    printed = capsys.readouterr()
    text = printed.out + printed.err
    assert '2 failed' in text, text


def test_a_file_that_still_fails_alone_after_a_collision_is_named_on_the_non_zero_path(monkeypatch, tmp_path, capsys):
    """The collision retry must run when the child returns non-zero, not only from the exception branch: with no
    exception raised it never ran and every run reported `0 isolated on retry` (16 Dec 2026)."""
    import subprocess as sp

    runner = _drive_one_session(monkeypatch, tmp_path, None)
    retried = []

    def run(args, **kwargs):
        handle = kwargs.get('stdout_handle')
        if handle is not None:
            handle.write('FAILED tests/test_absence_weight_accrual.py::test_x - psycopg.errors.UniqueViolation: '
                         'duplicate key value violates unique constraint "uq_x"\n'
                         '=================== 1 failed, 12 passed in 40.00s ===================\n')
            return sp.CompletedProcess(args, 1, None, None)
        return sp.CompletedProcess(args, 0, None, None)

    def retry_alone(*args, **kwargs):
        retried.append(args)
        return [], ['tests/test_absence_weight_accrual.py']

    monkeypatch.setattr(runner, 'run_killing_the_whole_tree', run)
    monkeypatch.setattr(runner, 'retryable_files', lambda root, files: (list(files), []))
    monkeypatch.setattr(runner, 'retry_alone', retry_alone)
    with pytest.raises(RuntimeError, match='CI suite failed in sessions: contract_probe_ci:1'):
        runner.main(tmp_path)
    assert retried, 'the collision retry never ran on the non-zero exit path'
    printed = capsys.readouterr()
    assert 'files still failing alone: tests/test_absence_weight_accrual.py' in printed.out + printed.err
