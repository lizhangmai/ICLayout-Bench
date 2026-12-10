"""Pure HTTP projections of durable runs, workspace state and judge reports."""

from benchmarking.execution.harness import PROCESS_FEEDBACK_CAPABILITY
from benchmarking.protocol import PUBLIC_OUTCOMES, USAGE_FIELDS


def status(data, workspace, events, now):
    if 'report' in data:
        state = 'error' if (data['report']['outcome'] == 'error' or
                            data.get('interrupted') and not data['submissions']) else 'complete'
    elif data.get('interrupted') and not data.get('closing'):
        state = 'error'
    elif data.get('closing') or workspace is not None and not workspace.active:
        state = 'evaluating'
    else:
        state = 'active'
    subs = data['submissions']
    checks = completed = 0
    evaluation_seconds = 0.0
    for event in events:
        checks += event.get('kind') == 'process_feedback.request'
        if event.get('kind') == 'process_feedback.result':
            completed += 1
            evaluation_seconds += event.get('data', {}).get('elapsed_seconds', 0.0)
    remaining = max(0, data['deadline_epoch'] - now)
    if state in {'complete', 'error'}:
        phase = state
    elif workspace is not None and not workspace.active:
        phase = 'evaluating'
    elif data.get('closing'):
        phase = 'draining' if any(x['state']=='running' for x in data['executions'].values()) else 'settling'
    else:
        phase = (workspace.budget.phase if workspace is not None and hasattr(workspace, 'budget')
                 else 'solving' if remaining else 'settling')
    budget = (workspace.budget.snapshot() if workspace is not None and hasattr(workspace, 'budget')
              else {'phase': phase, 'phase_budgets': data['limits'].get('phase_budgets', {})})
    if state in {'complete', 'error'}:
        remaining = 0
        budget = {'phase_budgets': data['limits'].get('phase_budgets', {}),
                  'solve_remaining_seconds': 0, 'command_remaining_seconds': 0,
                  'settlement_remaining_seconds': 0, 'evaluation_remaining_seconds': 0}
    budget.update(phase=phase, remaining_seconds=remaining,
                  overrun_seconds=(max(0, now-data['deadline_epoch']) if state == 'active' else
                      max(0, data.get('report', {}).get('elapsed_seconds', 0)-data['limits'].get('wall_seconds', 0))),
                  message=(f'Session {phase}.' if state in {'complete', 'error'} else 'Solve budget exhausted. Only finish existing work, submit or close; do not start another optimization round.'
                           if remaining == 0 else f'{remaining:.1f} seconds remain in the solve budget.'))
    return {'session_id': data['session_id'], 'state': state, 'phase': phase, 'created_at': data['created_at'], 'budget': budget,
                'deadline': data['deadline'], 'remaining_seconds': max(0, data['deadline_epoch']-now)
                if state == 'active' else 0,
                'active_execution_id': next((k for k, v in data['executions'].items() if v['state']=='running'), None),
                'last_submission': max(subs.values(), key=lambda s:s['sequence']) if subs else None,
                'capabilities': [PROCESS_FEEDBACK_CAPABILITY],
                'diagnostics': {'requests': checks, 'completed': completed, 'elapsed_seconds': evaluation_seconds},
                'opinions_remaining': 0,
                **({'recovery': data['recovery']} if 'recovery' in data else {})}


def result(data, status, judged=None):
    report = data.get('report', {})
    verdict = PUBLIC_OUTCOMES.get(report.get('outcome'))
    recovery_failed = data.get('interrupted') and not (report and status['last_submission'])
    if recovery_failed:
        verdict = 'error'
    metrics = {}
    failure_reason = report.get('evaluation_error')
    tool_failures = {}
    if judged is not None:
        metrics = judged.get('metrics', {})
        tool_failures = {name: job['failure'] for name, job in judged.get('jobs', {}).items() if job.get('failure')}
        rejected = [name + ': ' + job['status']
                    for name, job in judged.get('jobs', {}).items() if job['status'] != 'passed']
        if verdict in ('fail', 'error'):
            failure_reason = '; '.join(rejected) or 'Task requirements not satisfied'
    elif verdict in ('no_submission', 'error'):
        failure_reason = failure_reason or report.get('reason') or report.get('termination')
    storage_failure = next((item for item in tool_failures.values()
                            if item['category'] == 'storage_unavailable'), None)
    if verdict == 'error' and storage_failure is not None:
        failure_reason = storage_failure['code']
    return {'session_id': data['session_id'], 'state': status['state'], 'task_id': data['task_id'],
                'task_sha256': data['task_sha256'], 'condition': data['condition'], 'tool_identity': data['tool_identity'],
                'limits': data['limits'], 'evaluation_mode': 'self_run',
                'provenance': {'candidate': 'server_observed' if status['last_submission'] else 'unknown',
                                'interaction': 'server_observed', 'condition': 'participant_reported', 'usage': 'unknown'},
                'phase': status.get('phase'), 'budget': status.get('budget'),
                'usage': dict.fromkeys(USAGE_FIELDS), 'diagnostics': status['diagnostics'], 'submission': status['last_submission'], 'outcome': verdict,
                'termination': report.get('termination'),
                'task_success': None if recovery_failed else report.get('task_success'),
                'score': None if recovery_failed else report.get('score'), 'metrics': metrics,
                'failure_category': ('service_failure' if recovery_failed or report.get('termination') == 'infrastructure_error'
                                     else 'storage_unavailable' if verdict == 'error' and storage_failure is not None
                                     else 'license_unavailable' if verdict == 'error' and any(
                                         item['category'] == 'license_unavailable' for item in tool_failures.values())
                                     else 'evaluation_tool_error' if verdict == 'error' and (report.get('evaluation_error') or
                                         judged is not None and any(j['status'] == 'error' for j in judged.get('jobs', {}).values()))
                                     else 'unknown' if verdict == 'error' else None),
                'failure_scope': (data.get('checkpoint_failure') or {}).get('scope', 'session'),
                'failure_reason': (data.get('checkpoint_failure') or {}).get('code', data.get('startup_failure', 'service_interrupted'))
                if recovery_failed else failure_reason,
                'tool_failures': tool_failures, 'evidence': []}
