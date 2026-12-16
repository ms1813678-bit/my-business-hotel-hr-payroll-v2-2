"""Complete migrated CI suite across separately guarded synthetic databases.

No guard changes, selective deselection or hosted-readiness claim. Every test
file belongs to exactly one shard. Existing manual opt-in guards remain intact;
this dispatcher does not enable manual acceptance or certify skipped checks.
Only fresh fixed-name loopback databases are created. Existing DBs are refused.
"""
from pathlib import Path
import json
import os
import subprocess
import sys
import time

CYCLE_FILES=frozenset({'tests/test_return_register_cycle.py'})
# Measured wall seconds per file from hosted Windows runs (maximum over runs ab 45879745669, d2 45886513215,
# b8 45889838148 and 0d50811 45899381498; files >=5s only; others use the default). Four l8 files were
# never reached in any run (session cut by the 900s cap) and carry an ESTIMATE of 90s each.
# The earlier 8e1 table omitted the slow carry/leave/l8 files, so sessions hit the 900s cap.
# Weights only decide where contiguous chunk boundaries fall. Every file still runs
# exactly once, nothing is skipped. The chunk weights still aim well under 900 seconds; the hard
# per-session timeout is 1800 seconds because hosted runners were up to twice as slow on busy days
# (runs 46054180861 and 46054475638 lost session 3 of 5 to a 900 s timeout with every test passing).
WINDOWS_SECONDS_8E1={
    'tests/test_a1_department_asof.py':25,
    'tests/test_advance_routes.py':7,
    'tests/test_ai_atomic_corrections.py':22,
    'tests/test_ai_dispatch_http_pg.py':5,
    'tests/test_ai_error_http_pg.py':12,
    'tests/test_ai_pin.py':10,
    'tests/test_ai_plan_model_output.py':22,
    'tests/test_ai_selector_pg.py':11,
    'tests/test_ai_smart_scan.py':9,
    'tests/test_annual_zero_retry_after_growth_independent.py':12,
    'tests/test_attendance_evidence_review.py':46,
    'tests/test_attendance_upload_race_pg.py':29,
    'tests/test_auth_gate_queue_pg.py':6,
    'tests/test_backup_workflow.py':29,
    'tests/test_carry_allocation_retry.py':22,
    'tests/test_carry_availability_compact.py':35,
    'tests/test_carry_consumption_http_pg.py':176,
    'tests/test_carry_consumption_migration_pg.py':25,
    'tests/test_carry_expiry_http_pg.py':128,
    'tests/test_department_preparation_workflow.py':5,
    'tests/test_department_workbook_store.py':6,
    'tests/test_g4_payroll_carry_real_pg.py':19,
    'tests/test_g4_payroll_real_pg_chain.py':9,
    'tests/test_g4_payroll_real_pg_flow.py':12,
    'tests/test_g4_payroll_real_pg_month.py':5,
    'tests/test_g4_reward_types.py':14,
    'tests/test_g8a_monthly_boundary_oracle.py':6,
    'tests/test_g8b_ai_local_only_proof.py':7,
    'tests/test_item2_locale_states.py':6,
    'tests/test_l8_annual_source_adversarial.py':35,
    'tests/test_l8_annual_store_adversarial.py':15,
    'tests/test_l8_carried_balance_cycle_pg.py':23,
    'tests/test_l8_carry_allocation_forgery.py':17,
    'tests/test_l8_carry_availability_extra.py':6,
    'tests/test_l8_carry_consumption_adversarial.py':152,
    'tests/test_l8_cash_out_adversarial.py':6,
    'tests/test_l8_completed_year_adversarial.py':7,
    'tests/test_l8_consumer_v1_bounds_negative.py':47,
    'tests/test_l8_consumption_guard_roles.py':59,
    'tests/test_l8_expired_cash_backdate.py':8,
    'tests/test_l8_expiry_adversarial.py':97,
    'tests/test_l8_month_correction_pg.py':6,
    'tests/test_l8_next_year_admission_adversarial.py':142,
    'tests/test_l8_source_year_cash_binding.py':69,
    'tests/test_l8_transition_2026_real.py':92,
    'tests/test_l8_transition_stored_retry_negative.py':34,
    'tests/test_l8_year2_closing_consumers.py':50,
    'tests/test_l8_year2_composition.py':29,
    'tests/test_l8_year2_net_owner_adversarial.py':23,
    'tests/test_l8_year2_net_source.py':353,
    'tests/test_l8_year2_post_allocation.py':176,
    'tests/test_l8_year2_post_cash.py':90,
    'tests/test_l8_year2_recorded_source.py':419,
    'tests/test_l8_year3_post_allocation.py':90,
    'tests/test_l8_year_transition_replay.py':57,
    'tests/test_leave_annual_settlement_http_negative_pg.py':12,
    'tests/test_leave_annual_settlement_http_pg.py':30,
    'tests/test_leave_annual_settlement_migration_pg.py':15,
    'tests/test_leave_annual_settlement_source.py':12,
    'tests/test_leave_annual_settlement_store.py':15,
    'tests/test_leave_carry_allocation_store.py':11,
    'tests/test_leave_carry_availability.py':40,
    'tests/test_leave_carry_consumption.py':143,
    'tests/test_leave_carry_consumption_race_pg.py':13,
    'tests/test_leave_carry_expiry.py':189,
    'tests/test_leave_carry_grant.py':10,
    'tests/test_leave_cash_out_approved_item_http_pg.py':6,
    'tests/test_leave_cash_out_http_pg.py':7,
    'tests/test_leave_cash_out_migration_pg.py':10,
    'tests/test_leave_completed_year_source.py':8,
    'tests/test_leave_exact_adjustment.py':27,
    'tests/test_leave_month_close_readiness.py':11,
    'tests/test_leave_month_correction_0083_migration_pg.py':7,
    'tests/test_leave_month_earning.py':7,
    'tests/test_leave_month_earning_guards.py':7,
    'tests/test_leave_next_year_earning.py':15,
    'tests/test_leave_opening_apply.py':21,
    'tests/test_leave_opening_apply_races.py':11,
    'tests/test_leave_opening_receipt_consumers.py':12,
    'tests/test_leave_policy_impact.py':6,
    'tests/test_leave_recorded_source_versions.py':26,
    'tests/test_leave_register_preparation.py':21,
    'tests/test_leave_routes.py':5,
    # Measured on the dev box, 9 Dec 2026: three SQLite route cases on the leave sheet, 2 s.
    'tests/test_leave_sheet_expiry_notice.py':2,
    # Measured on the dev box, 9 Dec 2026: one PostgreSQL case on the RESTRICT foreign key, 1 s.
    'tests/test_leave_type_in_use_cannot_be_deleted_pg.py':1,
    # Measured on the dev box, 9 Dec 2026: three PostgreSQL cases on the overdraft rule, 1 s.
    'tests/test_leave_overdraft_approval_pg.py':1,
    'tests/test_leave_source_reconciliation.py':6,
    'tests/test_leave_synthetic_transition.py':17,
    'tests/test_leave_workbench_routes.py':5,
    'tests/test_leave_year_transition.py':106,
    'tests/test_leave_zero_decision.py':16,
    'tests/test_login_security.py':10,
    'tests/test_m3c.py':13,
    'tests/test_manual_opening_fullpath.py':13,
    'tests/test_manual_opening_identity_migration.py':12,
    'tests/test_month_earning_http_pg.py':35,
    # Measured 7 s on the dev box, 8 Dec 2026: six DB cases on the reviewer's overtime fixture.
    'tests/test_monthly_overtime_gate.py':10,
    'tests/test_opening_apply_http_pg.py':24,
    'tests/test_opening_rebind_http_pg.py':22,
    'tests/test_overtime_day_award.py':10,
    'tests/test_overtime_day_concurrency.py':14,
    'tests/test_overtime_day_routes.py':16,
    'tests/test_p2_register_payroll_protection.py':16,
    'tests/test_pay_basis_preview.py':14,
    'tests/test_payroll_guards.py':18,
    'tests/test_payroll_leave_cash_0081_migration_pg.py':8,
    'tests/test_payroll_leave_chain_roundtrip_pg.py':7,
    'tests/test_peer_manual_1003.py':11,
    'tests/test_postgres_migrations.py':10,
    'tests/test_reconciliation_approval.py':36,
    'tests/test_recovery.py':9,
    'tests/test_recovery_hardening.py':5,
    'tests/test_recovery_login_proof.py':7,
    'tests/test_recovery_restore_gate.py':5,
    'tests/test_reopened_installment_migration_pg.py':4,
    'tests/test_restore_cli_keyfile.py':9,
    'tests/test_restore_epoch_rebind.py':20,
    'tests/test_restore_interruption.py':11,
    'tests/test_restore_rebind_0080_downgrade_pg.py':16,
    'tests/test_restore_reconciliation.py':8,
    'tests/test_return_register.py':32,
    'tests/test_return_register_http_pg.py':32,
    'tests/test_role_matrix_static.py':5,
    'tests/test_roles.py':20,
    'tests/test_routes_security.py':50,
    'tests/test_security.py':10,
    'tests/test_sync_snapshot_pg.py':15,
    'tests/test_sync_uid_migration.py':10,
    'tests/test_sync_uid_models.py':10,
    'tests/test_sync_uid_roundtrip.py':44,
    'tests/test_telegram_reauth.py':7,
    'tests/test_test_db_guard.py':17,
    'tests/test_triage_fixes_v4.py':5,
    'tests/test_uid_discard_checkpoint_protection.py':7,
    'tests/test_unpaid_accruals.py': 1,
    'tests/test_windows_dependency_probe_packet.py':13,
    'tests/test_windows_parse_equivalence_harness.py':6,
    'tests/test_windows_trace_packet.py':6,
    'tests/test_year2_annual_consumer.py':32,
    'tests/test_year2_annual_expiry_shape.py':31,
    'tests/test_year_transition_migration_pg.py':15,
    'tests/test_zero_decision_http_pg.py':45,
    'tests/test_zero_expiry_downgrade_pg.py':11,
    'tests/test_zero_expiry_races_pg.py':83,
    'tests/test_zero_independent_review.py':8,
    'tests/test_zero_ui_owner_adversarial.py':12,
    'tests/test_fingerprint_windows_job.py':7,
    'tests/test_alert_outage_and_latency_pg.py':4,
    'tests/test_alert_queue_contracts_pg.py':12,
    'tests/test_alert_retry.py':17,
    'tests/test_attendance_name_clash.py':3,
    'tests/test_g4_item4_cap_exception.py':10,
    'tests/test_g4_item4_cap_exception_pg.py':34,
    'tests/test_g4_item4_debt_page.py':8,
    'tests/test_g4_item4_leaver_debt_pg.py':3,
    'tests/test_g4_item4_leaver_unpaid_installments_pins_pg.py':11,
    'tests/test_g4_item4_payment_methods.py':3,
    'tests/test_g4_item4_payment_methods_pg.py':11,
    'tests/test_g8b_ai_page_languages_pg.py':21,
    'tests/test_g8b_fallback_and_oversize_pg.py':40,
    'tests/test_g8b_injection_budget_memory.py':11,
    'tests/test_g8b_roles_and_incomplete_pg.py':58,
    'tests/test_g8b_routing_note_and_fallback_purity.py':13,
    'tests/test_g8b_zh_confirmation_pg.py':84,
    'tests/test_leave_month_earning_scheduled_tiers_pg.py':7,
    'tests/test_leave_policy_effective_migration_pg.py':12,
    'tests/test_leave_policy_effective_pg.py':11,
    'tests/test_leave_routes_cairo_today.py':4,
    'tests/test_leave_termination_release_date.py':30,
    'tests/test_leave_termination_short_service_http_pg.py':13,
    'tests/test_leave_termination_short_service_language_pg.py':10,
    'tests/test_login_webhook_async.py':15,
    'tests/test_recovery_throttle_edges.py':17,
    'tests/test_restore_fresh_install_passphrase_message.py':7,
    'tests/test_sync_conflict_unique_reason_downgrade_guard_pg.py':15,
    'tests/test_sync_device_cli.py':5,
    'tests/test_sync_device_pull.py':5,
    'tests/test_sync_repair_approval_pg.py':5,
    'tests/test_telegram_alerts_roles_pg.py':31,
    'tests/test_telegram_lockout_languages_pg.py':8,
    'tests/test_telegram_settings_access_and_leaks_pg.py':32,
    'tests/test_termination_decision_mutation_pins.py':8,
}
DEFAULT_SECONDS=2
CHUNKS=12
LINUX_CHUNKS=6
LINUX_TIMING_FILE=Path(__file__).with_name("ci_linux_seconds.json")
# The Windows weights, once measured from the START lines of a hosted run. While the file is absent the hardcoded table
# above stands in and an unmeasured file falls back to DEFAULT_SECONDS; once it is present the plan is held to the same
# rule as Linux, because a silent 2 s default planned 720 of 902 files at two seconds and a shard ran 85 minutes against
# a 31-minute plan (15 Dec 2026).
WINDOWS_TIMING_FILE=Path(__file__).with_name("ci_windows_seconds.json")
# The per-session cap and the Linux job ceiling have to agree, or a session that hits the cap is killed by the
# job instead of being reported by the suite. Run 47643395646 lost session 3 of 5 to the cap at 73% with every
# test passing, and the 90-minute job had no room left to say so. Six sessions at the cap plus the checkout,
# setup, migration, init and teardown reserve is 9,600 s, which is the Linux job ceiling in tests.yml (160 min).
# Six sessions at 1,800 s would need 11,400 s, so the cap came down to 1,500 s instead of raising the ceiling. The
# session count went up because 211 files on one database left rows that failed 22 later files, and one session per
# six chunks keeps each database smaller.
SESSION_TIMEOUT=1500
# One test that never returns should name itself, not take the whole session with it.
TEST_HANG_SECONDS=300
LINUX_JOB_CEILING=9600
LINUX_RESERVE=600
# A planned session must also fit the cap with headroom, so a slower runner day cannot turn the plan into a
# timeout: 0.7 of the cap is 1,260 s against the 1,000 s the measured plan needs.
LINUX_PLAN_HEADROOM=0.7
# How far above the smallest achievable largest session a split may sit while still counting as equally safe, when
# choosing which of those splits to ship (see linux_chunks).
LINUX_BALANCE_TOLERANCE=1.02


def windows_seconds(files):
    """Windows planning seconds per file, and whether they were measured.

    Measured weights come from ci_windows_seconds.json, in the same shape as the Linux map. Until that file exists the
    hardcoded table above is all there is, and an unmeasured file is planned at DEFAULT_SECONDS.
    """
    import json
    files=list(files)
    if WINDOWS_TIMING_FILE.is_file():
        profile=json.loads(WINDOWS_TIMING_FILE.read_text())
        unmeasured=[f for f in files if f not in profile['seconds']]
        if unmeasured:
            raise RuntimeError(
                f'{WINDOWS_TIMING_FILE.name} has no measured weight for {len(unmeasured)} tracked test file(s), so the '
                f'plan cannot be balanced before distribution: {", ".join(unmeasured)}. '
                f'Measure each file and add its seconds to the map.')
        return [profile['seconds'][f] for f in files], True
    return [WINDOWS_SECONDS_8E1.get(f,DEFAULT_SECONDS) for f in files], False


def check_windows_inventory(files):
    """Refuse a Windows plan whose map and inventory disagree, in either direction.

    Called with the whole tracked group, not a subset: an entry that no file matches carries weight nothing runs, and a
    file with no entry used to be planned at two seconds without a word (15 Dec 2026).
    """
    import json
    # The inventory is the whole tracked set, never the subset a caller happens to plan: a test that plans one group would
    # otherwise see every other file's weight as stale and refuse a map that is complete.
    if WINDOWS_TIMING_FILE.is_file():
        root=Path(__file__).resolve().parents[1]
        files={p.relative_to(root).as_posix() for p in (root/'tests').rglob('test_*.py')}
    else:
        files=set(files)
    source=WINDOWS_TIMING_FILE.name if WINDOWS_TIMING_FILE.is_file() else 'WINDOWS_SECONDS_8E1'
    entries=set(json.loads(WINDOWS_TIMING_FILE.read_text())['seconds']) if WINDOWS_TIMING_FILE.is_file() \
        else set(WINDOWS_SECONDS_8E1)
    stale=sorted(entries-files)
    if stale:
        raise RuntimeError(
            f'{source} carries weights for {len(stale)} file(s) that no longer exist: {", ".join(stale)}. '
            f'Remove them, or the plan carries weight nothing runs.')


def chunks(files,count=CHUNKS):
    """Contiguous, order-preserving split: smallest possible largest chunk, then the largest possible smallest chunk."""
    files=list(files)
    weights,_measured=windows_seconds(files)
    size=len(files)
    if size<count:raise RuntimeError('Every test file must run exactly once in a non-empty chunk.')
    prefix=[0]
    for weight in weights:prefix.append(prefix[-1]+weight)
    def cuts(low,high):
        # Cut points of a split into exactly count chunks with every chunk total in [low,high], or None.
        ends=[{0:None}]
        for _ in range(count):
            nxt={}
            for start in ends[-1]:
                for stop in range(start+1,size+1):
                    total=prefix[stop]-prefix[start]
                    if total>high:break
                    if total>=low and stop not in nxt:nxt[stop]=start
            ends.append(nxt)
        if size not in ends[-1]:return None
        out=[];stop=size
        for level in range(count,0,-1):
            start=ends[level][stop];out.append((start,stop));stop=start
        return out[::-1]
    high=max(weights)
    while cuts(1,high) is None:high+=1
    low=high
    while cuts(low,high) is None:low-=1
    spans=cuts(low,high)
    out=[files[start:stop] for start,stop in spans]
    if any(not group for group in out) or [f for group in out for f in group]!=files:
        raise RuntimeError('Every test file must run exactly once in a non-empty chunk.')
    return out


def _linux_frontier(prefix,count,size):
    """Pareto frontier of (smallest session, largest session) over every contiguous split into `count` chunks.

    A pair is kept only when no other split is at least as balanced on both sides, so the frontier holds exactly the
    trade-offs a chooser can make between the longest session and the shortest one.
    """
    layers=[[None]*(size+1) for _ in range(count+1)]
    layers[0][0]=[(float('inf'),0,None,None)]
    for c in range(1,count+1):
        for j in range(c,size+1):
            candidates=[]
            for i in range(c-1,j):
                previous=layers[c-1][i]
                if not previous:continue
                segment=prefix[j]-prefix[i]
                for k,(smallest,largest,_,_) in enumerate(previous):
                    candidates.append((min(smallest,segment),max(largest,segment),i,k))
            if not candidates:continue
            candidates.sort(key=lambda item:(-item[0],item[1]))
            kept=[];best_largest=float('inf')
            for item in candidates:
                if item[1]<best_largest:
                    kept.append(item);best_largest=item[1]
            layers[c][j]=kept
    return layers


def linux_chunks(files):
    """Minimax contiguous Linux-only planning weights, not a runtime guarantee.

    Current tracked inventory is the input, never the timing-map membership.
    A tracked file with no measured weight refuses the plan before distribution, rather than falling back to a
    default that silently unbalances the sessions (review, 10 Dec 2026).
    The database/migration lifecycle remains outside process partitioning.
    """
    import json
    files=list(files)
    profile=json.loads(LINUX_TIMING_FILE.read_text())
    root=Path(__file__).resolve().parents[1]
    unweighted=[f for f in files if f not in profile['seconds'] and (root/f).is_file()]
    if unweighted:
        raise RuntimeError(
            f'{LINUX_TIMING_FILE.name} has no measured weight for {len(unweighted)} tracked test file(s), so the '
            f'plan cannot be balanced before distribution: {", ".join(unweighted)}. '
            f'Measure each file and add its seconds to the map.')
    weights=[profile['seconds'].get(f,30) for f in files]
    if any(type(w) is not int or w<=0 for w in weights):
        raise RuntimeError('Positive integral Linux planning seconds required.')
    count=LINUX_CHUNKS
    if len(files)<count:
        raise RuntimeError('Non-empty Linux sessions required.')
    if count*SESSION_TIMEOUT+LINUX_RESERVE>LINUX_JOB_CEILING:
        raise RuntimeError('The per-session cap does not fit the Linux job ceiling.')
    prefix=[0]
    for w in weights:prefix.append(prefix[-1]+w)
    # Two steps, both read off the same frontier. First the smallest achievable largest session, because that is what
    # the session cap and the wall time of the job are about. Then, among the splits whose largest session is within 2%
    # of that, the one with the largest smallest session: balance is worth having where it costs nothing in risk, and
    # the 2% is a rule about which split to pick, not a tolerance the check may be widened to (review, 10 Dec 2026).
    layers=_linux_frontier(prefix,count,len(files))
    final=layers[count][len(files)]
    if not final:
        raise RuntimeError('Every test file must run exactly once in a non-empty chunk.')
    smallest_largest=min(item[1] for item in final)
    allowed=int(SESSION_TIMEOUT*LINUX_PLAN_HEADROOM)
    if smallest_largest>allowed:
        raise RuntimeError(f'Linux plan does not fit the {SESSION_TIMEOUT}s session cap: largest session '
                           f'{smallest_largest}s exceeds {allowed}s; update {LINUX_TIMING_FILE.name} with measured '
                           f'seconds or the chunk count.')
    within_risk=[(index,item) for index,item in enumerate(final) if item[1]<=smallest_largest*LINUX_BALANCE_TOLERANCE]
    index,chosen=max(within_risk,key=lambda pair:(pair[1][0],-pair[1][1]))
    groups=[];j=len(files);c=count
    while c>0:
        _smallest,_largest,i,previous_index=layers[c][j][index]
        groups.append(files[i:j]);j=i;c-=1;index=previous_index
    groups.reverse()
    if any(not group for group in groups) or [f for group in groups for f in group]!=files:
        raise RuntimeError('Every test file must run exactly once in a non-empty chunk.')
    planned=[]
    offset=0
    for group in groups:
        planned.append(prefix[offset+len(group)]-prefix[offset])
        offset+=len(group)
    allowed=int(SESSION_TIMEOUT*LINUX_PLAN_HEADROOM)
    if max(planned)>allowed:
        raise RuntimeError(f'Linux plan does not fit the {SESSION_TIMEOUT}s session cap: largest session {max(planned)}s '
                           f'exceeds {allowed}s; update {LINUX_TIMING_FILE.name} with measured seconds or the chunk count.')
    return groups


def math_ceil(seconds):
    """Whole planning seconds, never below one."""
    return max(1,int(seconds)+ (1 if seconds>int(seconds) else 0))


def measured_file_seconds(progress_text, end_seconds=None):
    """Per-file wall seconds from the START lines, so the Windows map can be measured from a real run.

    Each line's time belongs to the file the line before it names: the gap between one test starting and the next is
    the time the earlier test took, whichever file the later one is in. The last line has no successor, so the session's
    own end time closes it; without one the last test of a session is not measured rather than measured as zero. A test
    that stalls is charged to its own file, which is what the stall costs the plan.
    """
    starts=[]
    for line in progress_text.splitlines():
        parts=line.split()
        if len(parts)>=3 and parts[0]=='START' and parts[-1].count(':')==2:
            hours,minutes,seconds=(int(part) for part in parts[-1].split(':'))
            starts.append((parts[1].split('::')[0],hours*3600+minutes*60+seconds))
    if end_seconds is not None and starts:
        starts.append((starts[-1][0],end_seconds))
    totals={}
    for (earlier,started),(_,next_started) in zip(starts,starts[1:]):
        elapsed=next_started-started
        if elapsed<0:
            elapsed+=86400
        totals[earlier]=totals.get(earlier,0)+elapsed
    return totals


def _tree_pids(pid):
    """Every process below `pid`, found by looking rather than by waiting: /proc on POSIX, wmic on Windows.

    A group kill misses a descendant that left the group - a setsid helper, a docker or psql client whose child holds the
    other end of a pipe - and that descendant is exactly what keeps a wait alive. The tree is enumerated and every pid is
    killed on its own, so nothing survives because it moved out of the group (15 Dec 2026).
    """
    import subprocess as sp

    children = {}
    if os.name == 'nt':
        # wmic is not shipped on current Windows runners, so the enumeration goes through PowerShell CIM and is only an
        # extra: `taskkill /T /F` in _kill_tree is what actually kills the tree, and an enumeration that fails leaves that
        # path untouched (15 Dec 2026).
        try:
            out = sp.run(['powershell', '-NoProfile', '-NonInteractive', '-Command',
                          'Get-CimInstance Win32_Process | Select-Object ProcessId,ParentProcessId | '
                          'ConvertTo-Csv -NoTypeInformation'],
                         capture_output=True, text=True, timeout=30).stdout
        except Exception:                                   # noqa: BLE001 - enumeration is best effort
            return []
        for line in out.splitlines():
            parts = [part.strip('"') for part in line.split(',')]
            if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
                children.setdefault(int(parts[1]), []).append(int(parts[0]))
    else:
        for entry in os.listdir('/proc'):
            if not entry.isdigit():
                continue
            try:
                with open(f'/proc/{entry}/stat', encoding='utf-8', errors='replace') as handle:
                    fields = handle.read().rsplit(')', 1)[1].split()
                parent = int(fields[1])
            except (OSError, IndexError, ValueError):
                continue
            children.setdefault(parent, []).append(int(entry))
    found, queue = [], [pid]
    while queue:
        current = queue.pop()
        for child in children.get(current, []):
            if child not in found:
                found.append(child)
                queue.append(child)
    return found


def _kill_tree(pid, label):
    """Kill the group and then every pid in the tree, deepest first. Returns a short description for the log."""
    import signal
    import subprocess as sp

    results = []
    pids = _tree_pids(pid)
    print(f'  {label}: pid {pid} tree before the kill: {pids}', flush=True)
    for victim in reversed(pids):
        try:
            if os.name == 'nt':
                sp.run(['taskkill', '/F', '/PID', str(victim)], capture_output=True, text=True, timeout=20)
            else:
                os.kill(victim, signal.SIGKILL)
            results.append(f'{victim}:killed')
        except Exception as error:                          # noqa: BLE001 - the message is the point
            results.append(f'{victim}:{type(error).__name__}')
    try:
        if os.name == 'nt':
            group = sp.run(['taskkill', '/T', '/F', '/PID', str(pid)], capture_output=True, text=True, timeout=30)
            results.append(f'taskkill {group.returncode}')
        else:
            os.killpg(os.getpgid(pid), signal.SIGKILL)
            results.append('killpg SIGKILL')
    except Exception as error:                              # noqa: BLE001
        results.append(f'group:{type(error).__name__}')
    return ', '.join(results)


def _survivors(pid):
    """The pids of this tree still alive, with their command lines, for the log when a wait outlives its grace."""
    import subprocess as sp

    try:
        if os.name == 'nt':
            listed = sp.run(['tasklist', '/FO', 'CSV', '/NH'], capture_output=True, text=True, timeout=20).stdout
            alive = [p for p in _tree_pids(pid)]
            return [line for line in listed.splitlines() if any(f'"{p}"' in line for p in alive)]
        listed = sp.run(['ps', '-eo', 'pid,ppid,pgid,cmd'], capture_output=True, text=True, timeout=20).stdout
        alive = {pid, *_tree_pids(pid)}
        return [line.strip() for line in listed.splitlines()
                if line.split() and line.split()[0].isdigit() and int(line.split()[0]) in alive]
    except Exception as error:                              # noqa: BLE001
        return [f'could not list survivors: {type(error).__name__}: {error}']


def run_killing_the_whole_tree(args, *, cwd, env, timeout, stdout_handle=None, capture=False, label='step',
                               kill_grace=5):
    """Run a child in a session of its own and never wait on it past its cap, whatever its pipes say.

    The first version killed the process group and then called `communicate()`, which waits for end-of-file on the pipes.
    A descendant that left the group, or a client whose child holds the other end, keeps those pipes open, so the wait
    never returned: the Windows shard sat on one migration for two and a half hours past its 120 s timeout (job
    152810509841) and the Linux job on the same code sat thirteen minutes and forty seconds inside one (job 152865406890,
    15 Dec 2026), both with no exception and no named failure.

    Now the child's output goes to a file - the session log, or a temporary one when the caller wants the text - so no
    pipe exists to hold the wait open. The wait is `proc.wait(timeout=...)` on the process itself. On the cap the whole
    tree is enumerated and killed pid by pid as well as by group, the process is reaped within `kill_grace` seconds, and
    if it still will not die its surviving pids and command lines are printed before the named failure. Every path out of
    here is bounded.
    """
    import subprocess as sp
    import tempfile

    kwargs = dict(cwd=str(cwd), env=env, text=True)
    scratch = None
    if stdout_handle is not None:
        kwargs['stdout'] = stdout_handle
        kwargs['stderr'] = sp.STDOUT
    elif capture:
        scratch = tempfile.TemporaryFile(mode='w+', encoding='utf-8', errors='replace')
        kwargs['stdout'] = scratch
        kwargs['stderr'] = sp.STDOUT
    if os.name == 'nt':
        kwargs['creationflags'] = sp.CREATE_NEW_PROCESS_GROUP
    else:
        kwargs['start_new_session'] = True
    print(f'  {label}: starting pid tree for {args[1:]}', flush=True)
    child = sp.Popen(args, **kwargs)
    pid = child.pid
    print(f'  {label}: pid {pid}', flush=True)
    try:
        child.wait(timeout=timeout)
    except sp.TimeoutExpired:
        print(f'  {label}: pid {pid} passed {timeout}s, killing the whole tree', flush=True)
        print(f'  {label}: pid {pid} kill result: {_kill_tree(pid, label)}', flush=True)
        try:
            child.wait(timeout=kill_grace)
        except sp.TimeoutExpired:
            for line in _survivors(pid):
                print(f'  {label}: still alive: {line}', flush=True)
        print(f'  {label}: pid {pid} exited with {child.returncode} after the kill', flush=True)
        if scratch is not None:
            scratch.close()
        raise sp.TimeoutExpired(args, timeout)
    # The child's own exit code, never a constant: a caller that decides "did this pass" from a CompletedProcess built
    # with 0 counted every retried file as passing, so a red session read green (15 Dec 2026).
    if capture:
        text = None
        if scratch is not None:
            scratch.seek(0)
            text = scratch.read()
            scratch.close()
        return sp.CompletedProcess(args, child.returncode, text, None)
    return sp.CompletedProcess(args, child.returncode, None, None)


def time_of_day():
    """Seconds since midnight, the same clock the tests stamp their START lines with."""
    now=time.localtime()
    return now.tm_hour*3600+now.tm_min*60+now.tm_sec


def fixed_cost_seconds(fixed_from, progress_text):
    """What a session paid before its first test: process start, database create, migration.

    None when the session never started a test, because then there is nothing to subtract from and a zero would read as
    a free session.
    """
    first=first_start_seconds(progress_text)
    if first is None:
        return None
    elapsed=first-fixed_from
    elapsed=elapsed+86400 if elapsed<0 else elapsed
    # A session cannot spend a day before its first test. A number that large is a stale progress file or a clock that
    # moved, and printing it puts an impossible figure into the plan (86,394 s was printed on 15 Dec 2026).
    if elapsed<0 or elapsed>SESSION_TIMEOUT:
        return None
    return elapsed


def first_start_seconds(progress_text):
    """The time of day of the first START line, or None. The session's fixed cost is measured from it."""
    for line in (progress_text or '').splitlines():
        parts=line.split()
        if len(parts)>=3 and parts[0]=='START' and parts[-1].count(':')==2:
            hours,minutes,seconds=(int(part) for part in parts[-1].split(':'))
            return hours*3600+minutes*60+seconds
    return None


def merge_measurement(totals, session_seconds):
    """Keep the slowest appearance of a file: a plan built on the average under-plans the run that was slow."""
    for path,seconds in session_seconds.items():
        totals[path]=max(totals.get(path,0),seconds)
    return totals


def requested_shard(argv):
    """`--shard N/M`: run only session group N of M. Sessions, never files: a session owns one fresh database."""
    if '--shard' not in argv:
        return None
    at=argv.index('--shard')
    if at+1>=len(argv):
        raise RuntimeError('--shard needs N/M.')
    index,slash,total=argv[at+1].partition('/')
    if not slash or not index.isdigit() or not total.isdigit():
        raise RuntimeError('--shard needs N/M with whole numbers.')
    index,total=int(index),int(total)
    if total<1 or not 1<=index<=total:
        raise RuntimeError('--shard needs 1 <= N <= M.')
    return index,total


def session_planning_seconds(subset):
    """Planned seconds for one session on this platform.

    Shards were balanced on the Linux map on every platform, so on Windows a shard could carry sessions planned from
    seconds Windows does not spend (15 Dec 2026).
    """
    import json
    if sys.platform.startswith('linux'):
        profile=json.loads(LINUX_TIMING_FILE.read_text())
        return sum(profile['seconds'].get(f,30) for f in subset)
    return sum(windows_seconds(subset)[0])


def shard_sessions(sessions,index,total):
    """Split whole sessions across M shards, balanced by planned weight, and keep shard `index`.

    A session is the unit because it owns one freshly migrated database: splitting files across shards would put two
    shards on the same rows. Balancing uses the same measured map as the session split, and an unknown file keeps the
    conservative default rather than being dropped. The database name is left exactly as the session declares it: the
    shards run on separate machines, so nothing collides, and a prefix in front of the name broke the guards that read it
    (`synthetic_leave_` in app/leave_synthetic_transition.py:36, the disposable-name prefixes in
    tests/sync_uid_test_support.py:20) and turned eleven tests red for a naming convention.
    Widening those guards to accept a CI prefix was refused for the same reason.
    """
    weights=[session_planning_seconds(subset) for _,_,_,subset,_ in sessions]
    order=sorted(range(len(sessions)),key=lambda i:-weights[i])
    loads=[0]*total
    buckets=[[] for _ in range(total)]
    for i in order:
        lightest=min(range(total),key=lambda b:(loads[b],b))
        buckets[lightest].append(i); loads[lightest]+=weights[i]
    kept=[]
    for i in sorted(buckets[index-1]):
        database,name,number,subset,groups_total=sessions[i]
        kept.append((database,name,number,subset,groups_total))
    print(f'CI shard {index}/{total}: {len(kept)} of {len(sessions)} sessions, planned {loads[index-1]}s '
          f'(all shards: {loads})',flush=True)
    return kept


# What a Windows session may plan to, against the 1500 s cap. The cap is not moved: a session that plans close to it is
# a session that can be killed by the cap on a slow runner day, and the run then loses the tests after it with every one
# of them passing. 1200 s leaves the same quarter of headroom the Linux plan keeps.
WINDOWS_SESSION_TARGET=1200


def windows_group_longest(group, root=None):
    """The planned seconds of the longest session this group produces, after the workflow files get databases of their own."""
    root=root or Path(__file__).resolve().parents[1]
    isolated=workflow_files(root)
    return max((session_planning_seconds(subset) for _name,subset in database_runs('plan',group,isolated)),default=0)


def windows_chunks(files, root=None):
    """The smallest chunk count whose every Windows session plans within WINDOWS_SESSION_TARGET.

    Twelve chunks were chosen when the weights were a hardcoded table with a silent two-second default. With the measured
    map the same twelve leave sessions far above the target, so the count is chosen from the map: the least split that fits,
    because every extra chunk is another migrated database and another session's fixed cost.
    """
    for count in range(CHUNKS,CHUNKS*4+1):
        groups=chunks(files,count)
        if max(windows_group_longest(group,root) for group in groups)<=WINDOWS_SESSION_TARGET:
            return groups
    raise RuntimeError(f'No Windows split of {len(files)} file(s) fits {WINDOWS_SESSION_TARGET}s per session.')


def session_groups(files):
    if len(files)<CHUNKS*10:return [files]
    if sys.platform.startswith('linux'):return linux_chunks(files)
    check_windows_inventory(files)
    return windows_chunks(files)


def assignments(root):
    files=sorted(p.relative_to(root).as_posix() for p in (root/'tests').rglob('test_*.py'))
    if not files or not CYCLE_FILES.issubset(files):
        raise RuntimeError('Complete known test inventory required.')
    cycle=[f for f in files if f in CYCLE_FILES]
    leave=[f for f in files if f not in CYCLE_FILES]
    if not leave or not cycle or set(leave)&set(cycle) or sorted(leave+cycle)!=files:
        raise RuntimeError('Every test file must run exactly once.')
    return [('synthetic_leave_ci',leave),('synthetic_cycle_ci',cycle)]


ACCEPTANCE_SUFFIX='_acceptance.py'
# A file that builds a payroll run, an opening selection or a leave-year chain leaves rows a later file collides with
# (uq_payroll_runs_period_start on the same period, "Existing opening receipt", an open service period). It is a
# property of what the file does, not of its name: session 1 died on a non-acceptance file too.
WORKFLOW_MARKERS=('PayrollRun','LeaveOpeningSelection','LeaveMonthEarning')


def workflow_files(root):
    """The test files that build a workflow of their own, read from their source at planning time."""
    found=set()
    for path in sorted((root/'tests').rglob('test_*.py')):
        text=path.read_text(encoding='utf-8')
        if any(marker in text for marker in WORKFLOW_MARKERS):
            found.add(path.relative_to(root).as_posix())
    return found


def database_runs(name,group,isolated=frozenset()):
    """The files that share one database, split so no workflow acceptance file shares one with anything.

    A session gets one database; inside it, every `*_acceptance.py` file gets one of its own. Those files drive a whole
    workflow (a payroll run, an opening selection) and leave rows the next file collides with: session 1 died on
    uq_payroll_runs_period_start (period_start 2026-03-01) with every test in the file passing alone.
    The rest of the session still shares one database, so the run does not pay an initialisation per file.
    """
    alone=[f for f in group if f.endswith(ACCEPTANCE_SUFFIX) or f in isolated]
    shared=[f for f in group if f not in alone]
    runs=[(name,shared)] if shared else []
    for number,file in enumerate(alone,1):
        runs.append((f'{name}_a{number}',[file]))
    if sorted(f for _,files in runs for f in files)!=sorted(group):
        raise RuntimeError('Every test file must run in exactly one database.')
    return runs


# A database refusing a row because the same data is already there, from an earlier file in the same database. The marker
# set is a fallback for the collision class the marker files cannot predict: a file that builds a payroll run through a
# helper does not name PayrollRun, so it is not isolated up front and collides at run time.
# A file that leaves rows behind shows up in a later file as one of these, and running that file alone tells the two
# apart: if it passes alone it was the rows, and if it fails alone it is its own defect. A foreign key that points at a
# department another file removed, and a selection whose employee/department no longer matches, are the same shape as a
# duplicate key - both were missing from this list, so the 22 files that failed on b53230c6 were never retried alone and
# nothing in the log said whether they fail on their own (read off the Linux log).
COLLISION_MARKERS=('duplicate key value violates unique constraint','already exists','Existing opening receipt',
    'ForeignKeyViolation','employees_department_id_fkey',
    'Resolved employee/department selection no longer matches')


def session_totals(output):
    """The counts pytest printed for one session: passed, skipped, failed, errors.

    The log printed the session name and its file count and nothing else, and pytest's own output was kept only when
    the session failed, so a green suite could not be quoted as a number at all (11 Dec 2026). This reads the
    summary pytest already printed; it decides nothing and changes no session's outcome.
    """
    import re
    counts={'passed':0,'skipped':0,'failed':0,'errors':0}
    for match in re.finditer(r'(\d+) (passed|skipped|failed|error|errors)\b',output or ''):
        key=match.group(2)
        counts['errors' if key.startswith('error') else key]=int(match.group(1))
    return counts


def session_totals_line(name,number,total,files,output):
    """One readable line per session: the name, how many files it ran, and what pytest counted."""
    counts=session_totals(output)
    return (f'  session {number}/{total} totals: {files} file(s), '
            f'{counts["passed"]} passed, {counts["skipped"]} skipped, {counts["failed"]} failed, '
            f'{counts["errors"]} error(s)')


def _report_lock_holders(db, database):
    """Say who else is waiting on a lock in a session's database, before its migration starts.

    A migration waiting on another backend's lock looks exactly like a hung process in a log, and the job sits there with
    nothing to show for it (job 152943899327, 16 Dec 2026). This is a read on the connection the runner already holds: it
    prints what is waiting and decides nothing.
    """
    try:
        db.execute("SET lock_timeout = '5s'")
        rows = db.execute(
            "SELECT l.pid, a.state, l.locktype, l.relation::regclass::text, a.query "
            "FROM pg_locks l JOIN pg_stat_activity a ON a.pid = l.pid "
            "WHERE l.granted IS FALSE AND a.datname = %s LIMIT 5", (database,)).fetchall()
    except Exception as error:                              # noqa: BLE001 - a probe that fails must not stop a session
        print(f'  lock probe for {database} skipped: {type(error).__name__}: {error}', flush=True)
        return
    if rows:
        print(f'  lock probe for {database}: {len(rows)} waiting backend(s)', flush=True)
        for pid, state, locktype, relation, query in rows:
            print(f'    waiting pid {pid} state {state} {locktype} {relation}: {str(query)[:120]}', flush=True)
    else:
        print(f'  lock probe for {database}: nothing waiting', flush=True)


def last_started_file(output):
    """The file of the last START line in a session's own output, or None.

    A session killed at the cap leaves a log that stops mid-test. Naming that test's file is the difference between "the
    session hit its cap" and "look here" (15 Dec 2026).
    """
    import re
    found = None
    for match in re.finditer(r'^START (\S+?)::', output or '', re.M):
        found = match.group(1)
    return found


def has_pytest_summary(output):
    """Whether pytest printed its closing summary line, which is the only line that says the run finished."""
    import re
    return re.search(r'^=+ .*(passed|failed|error|errors|no tests ran|skipped).*=+\s*$', output or '', re.M) is not None


def failed_files(output):
    """The test files pytest named as failed, in order, without duplicates."""
    import re
    seen=[]
    for match in re.finditer(r'^FAILED ([^\s:]+)',output or '',re.M):
        if match.group(1) not in seen:
            seen.append(match.group(1))
    return seen


def retryable_files(root,files):
    """The failed files that are really in the tree, and the names that are not.

    A name is parsed out of pytest's output, and output is not evidence that the file exists: a test that stubs a
    failure names a path nothing wrote, and retrying it turned one honest failure into `file or directory not found`
    and a red session (15 Dec 2026).
    """
    present,missing=[],[]
    for file in files:
        (present if (root/file).is_file() else missing).append(file)
    return present,missing


def retry_alone(root,url,database,files,created,admin_dsn):
    """Run each failed file alone on a database of its own. Returns (files that pass alone, files that fail again)."""
    import psycopg
    from psycopg import sql
    passed,still_failing=[],[]
    files,missing=retryable_files(root,files)
    for name in missing:
        print(f'  collision retry skipped: {name} is not in the tree',flush=True)
        still_failing.append(name)
    for number,file in enumerate(files,1):
        retry_database=f'{database}_r{number}'
        with psycopg.connect(admin_dsn,autocommit=True) as db:
            db.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(retry_database)))
        created.append(retry_database)
        env=dict(os.environ,DATABASE_URL=url.set(database=retry_database).render_as_string(hide_password=False))
        print(f'  collision retry: {file} alone in {retry_database}',flush=True)
        # A retry that is itself killed at its cap must arrive as a named failure. Raised from inside main()'s own
        # except branch, a TimeoutExpired there left the log with a traceback and no session name (16 Dec 2026).
        try:
            run_killing_the_whole_tree([sys.executable,'-m','scripts.initialize_database'],cwd=root,
                                       env=dict(env,PYTHONFAULTHANDLER='1'),timeout=120,
                                       label=f'collision retry {file} migration')
        except subprocess.TimeoutExpired as error:
            raise RuntimeError(f'collision retry for {file} was killed at the {error.timeout}s cap while migrating') from error
        retry_args=[sys.executable,'-m','pytest','-v',file]
        try:
            ran=run_killing_the_whole_tree(retry_args,cwd=root,env=dict(env,PYTHONFAULTHANDLER='1'),
                                           timeout=SESSION_TIMEOUT,capture=True,label=f'collision retry {file}')
        except subprocess.TimeoutExpired as error:
            raise RuntimeError(f'collision retry for {file} was killed at the {error.timeout}s cap') from error
        result=(ran if ran is not None else subprocess.CompletedProcess(retry_args,1,None,None))
        print(result.stdout,flush=True)
        # A file that fails alone stays red. The retry exists to separate a collision from a real failure, never to turn
        # one into a pass.
        if result.returncode==0:
            passed.append(file)
        else:
            print(result.stderr,file=sys.stderr,flush=True)
            still_failing.append(file)
    return passed,still_failing


def main(root=None):
    """Run the suite. `root` is the tree the sessions write their logs and measurements into.

    A parameter, not a constant read from this file's own location: a test that drives `main()` used to have the session
    logs written into the repository root - the same files a running CI session keeps, so driving the runner from a test
    truncated the log of a real session and left twelve stray files behind. With a root of its own, a test writes only
    inside it (15 Dec 2026).
    """
    import psycopg
    from psycopg import sql
    from sqlalchemy.engine import make_url
    root=Path(root) if root is not None else Path(__file__).resolve().parents[1]
    url=make_url(os.environ['DATABASE_URL'])
    if (url.drivername!='postgresql+psycopg' or url.host not in {'localhost','127.0.0.1','::1'}
            or url.query):
        raise RuntimeError('Explicit loopback PostgreSQL test source required.')
    plan=assignments(root)
    admin=url.set(database='postgres',drivername='postgresql').render_as_string(hide_password=False)
    # One database per SESSION, not one per shard. Sessions in one database pollute each other: a file
    # that leaves a register row or an open service period makes a later file fail with a shape it never creates itself
    # (uq_employee_one_open_service_period, "Existing opening receipt", "Opening source selection changed", and the 37
    # register rows in test_threeway_adapter_department). The file that fails is not the file that is wrong, so fixing
    # them one at a time would hide the cause. Each session starts from its own freshly migrated database instead.
    sessions=[]
    for name,files in plan:
        groups=session_groups(files)
        for number,group in enumerate(groups,1):
            # Inside a session, every workflow acceptance file gets a database of its own.
            for database,subset in database_runs(f'{name}_s{number}',group,workflow_files(root)):
                sessions.append((database,name,number,subset,len(groups)))
    shard=requested_shard(sys.argv[1:])
    if shard:
        sessions=shard_sessions(sessions,shard[0],shard[1])
    # Refuse collisions before doing any work or dropping anything.
    created=[]
    measured={}
    isolated_by_marker=sum(len(subset) for _,_,_,subset,_ in sessions if len(subset)==1)
    isolated_on_retry=[]
    failure=None
    suite_failures=[]
    try:
        with psycopg.connect(admin,autocommit=True) as db:
            for database,_,_,_,_ in sessions:
                if db.execute('SELECT 1 FROM pg_database WHERE datname=%s',(database,)).fetchone():
                    raise RuntimeError('Fresh isolated CI databases required; name already exists.')
            for database,_,_,_,_ in sessions:
                db.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(database)));created.append(database)
        # One stamp for this run: a second run in the same tree used to write over the first one's session logs, so the
        # 140-file session that failed could not be read afterwards and the two tests it failed in had no names
        # (16 Dec 2026).
        run_stamp=time.strftime('%Y%m%d-%H%M%S')
        for database,name,number,group,total in sessions:
            # The session writes straight to a file instead of into this process's memory: a session killed at the
            # cap used to say only "11/12", and the log could not name the file it died in. The file survives the
            # kill, and the tail printed below names the last test that started (15 Dec 2026).
            session_log=root/f'ci-session-{name}-{number}-{run_stamp}.log'
            # pytest buffers a test's own output and loses it when the process is ended abruptly, so the tests append
            # the line they start on to a second file; the harness caps one test so a stall names itself instead of
            # eating the session (15 Dec 2026).
            progress_log=root/f'ci-progress-{name}-{number}.log'
            env=dict(os.environ,DATABASE_URL=url.set(database=database).render_as_string(hide_password=False),
                     PYTHONUNBUFFERED='1',CI_TEST_PROGRESS='1',CI_TEST_PROGRESS_FILE=str(progress_log),
                     TEST_HANG_SECONDS=str(TEST_HANG_SECONDS))
            _report_lock_holders(db, database)
            print(f'Full migrated CI session {name} {number}/{total} in {database}: {len(group)} test files',flush=True)
            # faulthandler on the migration too: a child that hangs must print where it hangs, not just the tests.
            # Its exit code is checked: a migration that failed left the session to run against an unmigrated database,
            # and the lock timeout's named error was thrown away with it (16 Dec 2026).
            try:
                migrated=run_killing_the_whole_tree([sys.executable,'-m','scripts.initialize_database'],cwd=root,
                                                    env=dict(env,PYTHONFAULTHANDLER='1'),timeout=120,capture=True,
                                                    label=f'{name} {number}/{total} migration')
                if migrated is not None and getattr(migrated,'returncode',0)!=0:
                    detail=(migrated.stdout or '').strip().splitlines()
                    raise RuntimeError(f'session {name}:{number} migration failed with exit {migrated.returncode}: '
                                       f'{detail[-1] if detail else "no output"}')
            except RuntimeError as migration_error:
                # Named and recorded where the session is, not raised out of the loop: a session whose database was never
                # migrated must fail as that session, and the reason travels with it (16 Dec 2026).
                suite_failures.append((name,number,migration_error))
                print(f'CI session failed: {name} {number}/{total} ({migration_error})',file=sys.stderr,flush=True)
                continue
            print(f'  session {number}/{total}: {len(group)} test files',flush=True)
            started=time.monotonic()
            # Wall clock before the database exists: the first START line minus this is what the session paid before
            # its first test - process start, database create, migration. The plan needs that number separately from
            # the tests, because 655 of shard 2's 704 sessions ran a single file (15 Dec 2026).
            fixed_from=time_of_day()
            retried=set()
            try:
                with session_log.open('w',encoding='utf-8',errors='replace') as handle:
                    # The same tree kill: a pytest child that leaves a helper running keeps the log handle open and the
                    # session hangs past its cap with nothing in the log to say why.
                    session_args=[sys.executable,'-m','pytest','-v',*group]
                    ran=run_killing_the_whole_tree(session_args,cwd=root,env=dict(env,PYTHONFAULTHANDLER='1'),
                                                   timeout=SESSION_TIMEOUT,stdout_handle=handle,
                                                   label=f'{name} {number}/{total} tests')
                    # A stand-in may hand back its own result object; the real helper hands back a CompletedProcess
                    # carrying the child's exit code.
                    completed=(ran if ran is not None else subprocess.CompletedProcess(session_args,0,None,None))
            except (subprocess.CalledProcessError,subprocess.TimeoutExpired,RuntimeError) as exc:
                # A failing session must not silently leave later chunks unrun.
                output=(session_log.read_text(encoding='utf-8',errors='replace')
                        if session_log.exists() else '') or getattr(exc,'stdout','') or ''
                progress=(progress_log.read_text(encoding='utf-8',errors='replace')
                          if progress_log.exists() else '')
                # What pytest wrote, kept apart from the progress log. A parametrized test ID can carry a marker's own
                # words - "Advance installment schedule already exists with a different count." is a test name in
                # test_ai_error_display - and the progress log is appended to the printed output below. Reading the
                # marker out of that append turned a red session into a "recovery" with no file retried at all, so the
                # failure vanished and main() returned green (15 Dec 2026, Windows shard 2).
                session_text=output
                finished=time.localtime()
                merge_measurement(measured,measured_file_seconds(
                    progress,finished.tm_hour*3600+finished.tm_min*60+finished.tm_sec))
                fixed=fixed_cost_seconds(fixed_from,progress)
                print(f'  session {name} {number}/{total} ended after {time.monotonic()-started:.1f}s'
                      + (f', {fixed}s before its first test' if fixed is not None else ''),flush=True)
                if progress:
                    output=f'{output}\n--- test progress ---\n{progress}'
                if output:
                    if isinstance(exc,subprocess.TimeoutExpired):
                        # The kill is the evidence: say where it happened, with the last lines the session wrote.
                        print(f'  session {number}/{total} stopped at the {SESSION_TIMEOUT}s cap; last lines:',flush=True)
                        print('\n'.join(output.splitlines()[-40:]),flush=True)
                    else:
                        print(output,flush=True)
                # A file that died because another file in the same database already wrote the same row is an
                # environment collision, not a product failure: run it alone on a fresh database before calling the
                # session red. A file that fails alone stays red, with its own output printed.
                if isinstance(exc,subprocess.TimeoutExpired):
                    # The cap is the answer. A session killed at it did not finish, so nothing in it can be recovered:
                    # a retry over an empty failed list reported "recovered after retry" for a session whose last tenth
                    # never ran (70aeba8d, run 49464048738, session 3/12, 15 Dec 2026).
                    running=last_started_file(session_text) or last_started_file(progress) or 'no test started'
                    exc=RuntimeError(f'session {name}:{number} was killed at the {SESSION_TIMEOUT}s cap '
                                     f'while running {running}')
                    suite_failures.append((name,number,exc))
                    print(f'CI session failed: {name} {number}/{total} ({exc})',file=sys.stderr,flush=True)
                    continue
                retried=set()
                named=failed_files(session_text)
                # A retry needs a file pytest named. Markers with nothing named retried nothing and reported a recovery,
                # which is the same silence in another shape.
                if named and any(marker in session_text for marker in COLLISION_MARKERS):
                    try:
                        retried_now,still_failing=retry_alone(root,url,database,named,created,admin)
                    except RuntimeError as retry_error:
                        # The retry's own cap, said as a session failure with the session's name on it.
                        suite_failures.append((name,number,retry_error))
                        print(f'CI session failed: {name} {number}/{total} ({retry_error})',file=sys.stderr,flush=True)
                        continue
                    retried.update(retried_now)
                    isolated_on_retry.extend(retried_now)
                    if not still_failing:
                        print(f'CI session recovered after retry: {name} {number}/{total} '
                              f'({len(retried_now)} file(s) passed alone)',flush=True)
                        continue
                    exc=RuntimeError(f'files still failing alone: {", ".join(still_failing)}')
                suite_failures.append((name,number,exc))
                print(f'CI session failed: {name} {number}/{total} ({type(exc).__name__}: {exc})',file=sys.stderr,flush=True)
            else:
                finished=time.localtime()
                merge_measurement(measured,measured_file_seconds(
                    progress_log.read_text(encoding='utf-8',errors='replace') if progress_log.exists() else '',
                    finished.tm_hour*3600+finished.tm_min*60+finished.tm_sec))
                finished_progress=(progress_log.read_text(encoding='utf-8',errors='replace')
                                   if progress_log.exists() else '')
                fixed=fixed_cost_seconds(fixed_from,finished_progress)
                print(f'  session {name} {number}/{total} took {time.monotonic()-started:.1f}s'
                      + (f', {fixed}s before its first test' if fixed is not None else ''),flush=True)
                logged=(session_log.read_text(encoding='utf-8',errors='replace')
                        if session_log.exists() else '')
                # A stubbed run in the contract tests returns its output on the object instead of writing a file.
                written=logged or getattr(completed,'stdout','') or ''
                if logged and not has_pytest_summary(written):
                    # A log that stops without pytest's closing line is a run that did not finish, whatever the exit code
                    # says. The file it stopped in is named so the next reader starts there (15 Dec 2026).
                    running=last_started_file(written) or 'no test started'
                    exc=RuntimeError(f'session {name}:{number} ended without a pytest summary line, '
                                     f'last started {running}')
                    suite_failures.append((name,number,exc))
                    print(f'CI session failed: {name} {number}/{total} ({exc})',file=sys.stderr,flush=True)
                    continue
                counts=session_totals(written)
                if completed.returncode!=0 or counts['failed'] or counts['errors']:
                    # Two separate signals, neither a substitute for the other. The child's exit code was never read
                    # after the pipe fix, so a session whose files failed read green and every later verdict was built
                    # on it; and a session can count failures while its child returns zero, which is exactly what a
                    # green 3/3 job with `2 failed` in its own totals line looked like (16 Dec 2026).
                    named=failed_files(written)
                    detail=(f'exit {completed.returncode}, {counts["failed"]} failed, {counts["errors"]} error(s)'
                            + (f'; files: {", ".join(named)}' if named else ''))
                    if named and any(marker in written for marker in COLLISION_MARKERS):
                        try:
                            retried_now,still_failing=retry_alone(root,url,database,named,created,admin)
                        except RuntimeError as retry_error:
                            suite_failures.append((name,number,retry_error))
                            print(f'CI session failed: {name} {number}/{total} ({retry_error})',file=sys.stderr,flush=True)
                            continue
                        retried.update(retried_now)
                        isolated_on_retry.extend(retried_now)
                        if not still_failing:
                            print(f'CI session recovered after retry: {name} {number}/{total} '
                                  f'({len(retried_now)} file(s) passed alone)',flush=True)
                            continue
                        detail=f'files still failing alone: {", ".join(still_failing)}'
                    exc=RuntimeError(f'session {name}:{number} failed ({detail})')
                    suite_failures.append((name,number,exc))
                    # The failing output is printed here, not only at the cap and in the retry: a session that failed
                    # with a plain exit code left the job saying `1 failed` and nothing about which assertion, and the
                    # next run of the same tree had already overwritten its log (16 Dec 2026).
                    print(f'  session {number}/{total} failed; pytest output (last 40 lines):',flush=True)
                    print('\n'.join(written.splitlines()[-40:]),flush=True)
                    print(f'CI session failed: {name} {number}/{total} ({exc})',file=sys.stderr,flush=True)
                    continue
                print(session_totals_line(name,number,total,len(group),written),flush=True)
        print(f'CI isolation report: {isolated_by_marker} file(s) isolated by marker, '
              f'{len(isolated_on_retry)} isolated on retry',flush=True)
        # The measured seconds per file, written where the workflow can print and upload them: a hosted run is the only
        # place Windows time can be measured, and the map is what the next plan is built from (15 Dec 2026).
        if measured and not sys.platform.startswith('linux'):
            measured_path=root/(f'ci_windows_seconds_measured-{shard[0]}of{shard[1]}.json' if shard
                                else 'ci_windows_seconds_measured.json')
            entries=',\n'.join(f'  {json.dumps(path)}: {math_ceil(seconds)}'
                               for path,seconds in sorted(measured.items()))
            measured_path.write_text(
                '{\n'
                '  "qualification": "Measured from the START lines of this run: the gap between one test starting and the '
                'next belongs to the earlier test\'s file, and the last test of a session is closed by the session\'s own '
                'end. A file seen in more than one session keeps its slowest appearance. A file with no entry was not '
                'reached.",\n'
                f'  "sources": [{json.dumps(os.environ.get("GITHUB_SHA","unknown-sha") + "/" + os.environ.get("GITHUB_RUN_ID","unknown-run"))}],\n'
                '  "seconds": {\n'
                f'{entries}\n'
                '  }\n'
                '}\n',encoding='utf-8')
            print(f'Measured Windows seconds for {len(measured)} file(s) written to {measured_path.name}',flush=True)
        if suite_failures:
            raise RuntimeError('CI suite failed in sessions: '+', '.join(f'{name}:{number}' for name,number,_ in suite_failures))
    except BaseException as exc:
        failure=exc
        raise
    finally:
        # Drop only the DBs this exact invocation successfully created.
        cleanup_errors=[]
        if created:
            try:
                with psycopg.connect(admin,autocommit=True) as db:
                    for name in reversed(created):
                        try:
                            db.execute(sql.SQL('DROP DATABASE {}').format(sql.Identifier(name)))
                        except Exception:
                            cleanup_errors.append(name)
            except Exception:
                cleanup_errors.extend(name for name in created if name not in cleanup_errors)
        if cleanup_errors:
            message='CI cleanup failed for owned databases: '+', '.join(cleanup_errors)
            if failure is not None:
                print(message,file=sys.stderr)
            else:
                raise RuntimeError(message)


if __name__=='__main__':main()
