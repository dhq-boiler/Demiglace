"""Stage a new review suite without copying the working tree's credentials or user data."""
from pathlib import Path
import json
import shutil
import sys
from justice_ai import fingerprint, FIXTURES

root=Path(__file__).resolve().parents[1]


def stage(target):
    target.mkdir(exist_ok=False,parents=True)
    for name in ('justice_ai.py','justice_runner.py','justice_request.ps1','pull_combination.py','justice_env.py','justice_identity.ps1'):
        shutil.copyfile(root/'ops'/name,target/name)
    suite=target/'suite'
    for name in ('src','experiments/governance','artifacts/ui/node_modules/playwright-core'):
        shutil.copytree(root/name,suite/name,ignore=shutil.ignore_patterns('__pycache__','obj','*.user','.vs',
            *(['bin'] if name=='src' else [])))
    for name in ('ops/workspace_display_ux.cjs','docs/design/duties.md',
                 'docs/review-50-receipt.json',
                 'docs/review-55-receipt.json','docs/design/aws-poc.md',
                 'docs/review-174-receipt.json',
                 'ops/ai_transfer_ux.cjs',
                 'ops/service_management_ux.cjs',
                 'ops/monitoring_ux.cjs',
                 'ops/incident_analysis_ux.cjs',
                 'ops/operations_changes_ux.cjs',
                 'ops/incident_work_ux.cjs',
                 'ops/operations_manuals_ux.cjs',
                 'ops/incident_management_ux.cjs',
                 'ops/capture_region.cjs',
                 'ops/capture_rows.py',
                 'ops/review_captures_ux.cjs',
                 'docs/review-captures.md',
                 'ops/artifact_map_ux.cjs',
                 'ops/resume_lab.py',
                 'ops/resume_score.py',
                 'ops/resume_probe.py',
                 'ops/resume_task.md',
                 'ops/resume_rubric.json',
                 'docs/resume-results.json',
                 'docs/resume-lab.md',
                 'ops/work_context_ux.cjs',
                 'docs/starting-brief.md',
                 'ops/handoffs_ux.cjs',
                 'docs/work-handoffs.md',
                 'ops/first_use.py','ops/first_use_report.py','ops/first_use_ux.cjs',
                 'docs/first-use.md','docs/first-use-task.md',
                 'ops/demo.py',
                 'ops/demo_ux.cjs',
                 'docs/local-demo.md',
                 'ops/issue_refresh_ux.cjs',
                 'ops/unfinished_ux.cjs','ops/assignee_requirement_ux.cjs',
                 'ops/review_stages_ux.cjs','ops/automatic_triage_ux.cjs','ops/desktop_notifications_ux.cjs',
                 'ops/readme_walkthrough_ux.cjs','docs/operations.md','docs/design/README.md','docs/release-decision.md',
                 'docs/images/issue-board-light.png','docs/images/issue-board-dark.png',
                 'docs/images/requirements-check-light.png','docs/images/requirements-check-dark.png',
                 'docs/review-175-196-receipts.json','ops/decision_followup_ux.cjs','ops/followup_runner.py','ops/triage_runner.py',
                 'ops/public_translation_review_ux.cjs','ops/settings_ux.cjs','ops/ai_completion_ux.cjs',
                 'ops/self-work.ps1','ops/self-visibility-test.ps1','docs/review-188-receipt.json',
                 'ops/self-decision.ps1','ops/decision_records_ux.cjs','ops/session_restore_ux.cjs',
                 'ops/initial_tags_ux.cjs','ops/document_notifications_ux.cjs',
                 'ops/public_translation_runner.py','ops/automatic_translation_ux.cjs',
                 'docs/review-161-168-receipts.json','ops/member_translation_ux.cjs',
                 'ops/public_translation_batch_ux.cjs','ops/public_translation_workspace_ux.cjs',
                 'docs/review-145-160-receipts.json','docs/design/public-issue-fields.md',
                 'ops/guest_mermaid_ux.cjs','ops/mermaid_ux.cjs','ops/guest_documents_ux.cjs',
                 'ops/tag_timeline_ux.cjs','ops/live_list_ux.cjs','ops/public_translation_ux.cjs','ops/public_posting_ux.cjs',
                 'ops/public-directory.nginx.conf','ops/public-posting.nginx.conf',
                 'ops/mcp-gateway.nginx.conf','ops/mcp_projects_ux.cjs','ops/client_lifetime_ux.cjs','ops/client_scopes_ux.cjs',
                 'ops/mcp_permissions_ux.cjs',
                 'docs/ai-development-research.md','docs/postwp-first-receipt.json','docs/web-7616ae0-receipt.json',
                 'docs/web-137-138-receipts.json','docs/web-139-141-receipts.json','docs/web-142-receipt.json','README.md','LICENSE',
                 'ops/review_handoff_ux.cjs','ops/guest_workspace_ux.cjs','ops/guest_cards_ux.cjs',
                 'Dockerfile','compose.yaml','.dockerignore','vendor/silverhamu.tar.gz','vendor/SilverHamu.LICENSE',
                 'ops/justice_env.py','ops/justice_identity.ps1','ops/justice_request.ps1',
                 'ops/usage.rs','ops/verify.py','ops/document_impact.py','ops/documents_ux.cjs','ops/self-thread.ps1','ops/self_thread_ux.cjs','ops/duties_ux.cjs','ops/legislation_ux.cjs','ops/work_ux.cjs','ops/workspace_ux.cjs','ops/focus_ux.cjs','ops/participation_ux.cjs','ops/dashboard_ux.cjs',
                 'compose.git-documents.yaml','ops/git_documents.py','ops/git_documents_ux.cjs',
                 'ops/justice_stage.py','ops/dogfooding_ux.cjs','ops/justice_candidate.py','ops/postwp_media.py','ops/document_trace_test.cjs','ops/document_diff_test.cjs','ops/document_diff_ux.cjs','ops/code_explanation.py','ops/assignment_agent.py','ops/issue_tools_ux.cjs','ops/handoff_ux.cjs','ops/inspection_agent.py','ops/translation_agent.py',
                 'ops/justice_runner.py','ops/justice_ai.py','ops/pull_combination.py','ops/justice_ux.cjs','ops/wordmark_ux.cjs','ops/issue_agents_ux.cjs','ops/member_history_ux.cjs','ops/display_name_ux.cjs','ops/invite_ux.cjs','ops/constitution_ux.cjs','ops/project_name_ux.cjs','ops/notice_ux.cjs','ops/shortcut_ux.cjs','ops/issue_flow_ux.cjs','ops/markdown_ux.cjs',
                 'ops/tags_ux.cjs','ops/cloud_quote_ux.cjs','ops/hours_review.cjs','ops/self-hours.ps1','ops/hours_fixture.ps1',
                 'ops/work_runner.py','ops/work_sandbox.py','ops/git_procedure.py','ops/justice_scope.py','ops/backup.py',
                 'ops/github_stub.py','ops/github_ux.cjs','ops/pull_queue_ux.cjs',
                 'ops/pr_connector.py','ops/pr_git.py','ops/pr_host.py','ops/pr_fixture.py','ops/pr_ux.cjs',
                 'ops/pr.Dockerfile','ops/pr.Dockerfile.dockerignore','compose.pulls.yaml',
                 'ops/work_usage.py','ops/audit_decision.py',
                 'ops/volume_archive.py','ops/self_probe.py','ops/self_snapshot.py','ops/self_restore.py'):
        (suite/name).parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(root/name,suite/name)
    for source in (root/'ops').glob('*_test.py'):
        shutil.copyfile(source,suite/'ops'/source.name)
    from justice_ai import read_catalog, CATALOG_DIGEST
    from development_review_test import check_implementations
    import hashlib
    # Historical sources are test inputs, never part of the deployed application.
    for number, digest in FIXTURES.items():
        path = root/'artifacts'/f'review-{number}.zip'
        if path.exists():
            if path.is_symlink() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
                raise ValueError('Unexpected review fixture')
            shutil.copyfile(path, suite/'artifacts'/path.name)
    raw=(suite/'src/ReviewCatalog.json').read_bytes()
    if hashlib.sha256(raw).hexdigest()!=CATALOG_DIGEST:
        raise ValueError('Catalog changed during staging')
    check_implementations(suite,read_catalog(raw))
    from review_50_test import read_receipt
    read_receipt(suite)
    from review_55_test import read_receipt as read_debugger_receipt
    read_debugger_receipt(suite)
    return fingerprint(suite)


if __name__=='__main__':
    out=Path(sys.argv[1])
    print(stage(out))

