# Demiglace operations guide

[Back to the quick start](../README.md) · [Browse the public project](https://demiglace.dhq-boiler.dev/public/dogfooding)

Run commands from the repository root. Start with the local stack and add only the integrations you need. The Windows examples in this guide use specific test applications and are optional.

| Task | Start here |
| --- | --- |
| Run from source | [Start the stack](#start-the-stack) · [Local HTTPS](#local-https) · [Create accounts](#first-login-and-invitations) |
| Manage a project | [Preferences](#project-settings-and-preferences) · [Issues](#creating-and-updating-issues) · [Board and notifications](#issue-list-kanban-board-and-notifications) |
| Review a change | [Pull requests](#managing-pull-requests-from-issues) · [One-issue MCP check](#check-one-issue-through-mcp) · [Review stages](#separate-ai-and-human-reviews) |
| Connect tools | [GitHub issues](#importing-and-linking-github-issues) · [REST and MCP](#rest-and-mcp-integrations) · [Permission API](#permission-api-scope) |
| Reproduce a bug | [Windows preflight](#preflight-checks-on-windows-devices) · [Record a sample](#recording-a-synthetic-apps-save-operation-with-windows-kit) · [Replay](#replay-queue) |
| Operate and recover | [Incidents](#responding-to-incidents) · [Monitoring](#receiving-monitoring-alerts) · [Services and SLA](#services-and-sla) · [Investigations and fixes](#linking-an-investigation-and-its-fixes) · [Analysis](#reviewing-evidence-and-preventing-a-recurrence) · [Runbooks](#reading-git-runbooks) · [Changes](#managing-changes-and-operational-checks) · [Storage](#startup-order-and-storage) · [Audit](#system-audit) · [Evidence](#evidence-protection) · [Recovery and tests](#shutdown-recovery-and-verification) |

## Start the stack

Demiglace is a web application for managing software development and bug-fix issues alongside their change history and verification results. It is available under the [MIT License](../LICENSE).

Browse published issues without signing in. Register a free passkey to open a public issue. The public issue list refreshes automatically while you browse. Use the globe to switch between English and Japanese, and the sun or moon to change themes. [How the public index works](dogfooding.md)

[Self-development issue list (members only, certificate required)](https://demiglace.dhq-boiler.dev/members.html#issues) | [Self-development workflow](self-development.md) | [Terminology](terminology.md) | [Requirements v0.3](requirements.md) | [Legacy work ID mapping](self-migration.md)

[Local evaluation release decision and limitations](release-decision.md) | [Installing the ZIP release, registering devices, and recovering data](local-release.md). The instructions below are for running from source. UI labels are translated for reference.

Use Docker Desktop with Linux containers and Docker Compose. The first build downloads the base images and dependencies. This setup requires no AWS account, AI subscription, or Windows runner.

```powershell
docker compose up -d --build --wait
docker compose ps
docker compose exec -T web cat /vault/server.pem | Set-Content -Encoding ascii demiglace-local.pem
curl.exe --cacert demiglace-local.pem https://127.0.0.1:5188/api/status
```

On a fresh installation, [create the first administrator](#first-login-and-invitations) before signing in. Enter your personal key on the [project page](https://127.0.0.1:5188/) and select a project. The menu shows options such as requirements deliberation and auditing according to your permissions. In the issue list, press `/` to focus the search field and use the status filter to narrow the results. On narrow screens, open the menu to navigate and press `Esc` to close it. The original `/members.html` page is also available.

The [status page](https://127.0.0.1:5188/index.html) shows connectivity, verification records, and retained memory. Exit code 0 for the init service indicates successful initialization. If the port is already in use, set `$env:DEMIGLACE_PORT=5189` before startup. The current setup is designed for a single host. You can manage issues from the list or Kanban board. Automatic replay is available only for the save exception sample. Keep this instance private.

### Local HTTPS

The published port serves HTTPS only. On first startup, the system creates a self-signed certificate for localhost and 127.0.0.1. The OS trust settings stay as configured. If you see a certificate warning, compare the certificate with the public certificate extracted on the host and proceed only in a trusted environment. The command above uses that public certificate to verify the connection. The certificate is valid for 365 days. To renew it, stop Web and replace server.pem and server.key together in the vault. **Keep data.key unchanged.**

## First Login and Invitations

The host administrator runs the following command, replacing alice with the user's name. Use 1–32 characters, beginning with a lowercase ASCII letter and using only lowercase ASCII letters, digits, hyphens, and underscores.

```powershell
docker compose exec web dotnet Demiglace.dll user create-admin alice
```

For a new installation, the command above creates a system administrator. When upgrading an existing installation, run `docker compose exec web dotnet Demiglace.dll user promote alice` only for existing users responsible for listing all projects and creating new ones. Promotion is manual. Use `user demote alice` to remove system administrator privileges. Promotion and demotion preserve the user's personal key and project permissions. Use `user create bob` to create a regular user. See [Basic roles and screens](design/duties.md).

1. Give the generated personal key only to its owner. Keep it out of chat, URLs, and repositories. Enter it on the login screen and create a project. Reloading the same tab preserves the session.
2. Issue a separate key for each other user. A membership administrator invites the user by specifying their registered name, roles, and an expiration date if needed. The invitee must select **Join** before they can act within the project.
3. Use **Edit** to change roles or expiration dates. Use **Revoke** to revoke a membership or invitation. The last active membership administrator with no expiration date must remain in place. Reload the latest data if an update conflicts.
4. If a key is lost, run user rotate alice to reissue it. Use disable to invalidate the key. Rotating the key reactivates the same user ID and preserves existing memberships. Revoke the user's memberships when they leave. Exit code 2 means invalid input, 3 means a duplicate or unregistered name, and 4 means the operation would disable the last administrator.

The creator receives all six operational roles defined in the [permissions matrix](design/README.md#権限表). Invite the system auditor separately. Reading confidential logs, recordings, or files requires separate explicit permission. Personal keys are for human users only and remain valid until revoked. This local HTTPS setup only supports access from the host device. The status page is available before login.

### Project settings and preferences

After signing in, open **Project settings** from the sidebar or the project dashboard. Search by the task you want to perform, such as “triage”, “translations” or “GitHub”. The page shows the controls available to your current role. Use **Members** for invitations, **AI agents** for agent permissions and **Integration keys** for issuing or revoking keys. A product owner can change public access under **Project visibility** on a project configured for public access. Existing links to individual settings pages still work.

New projects start in **Lv.1 Light**. Use the issue board, comment on tickets, or open **AI integrations** from the dashboard to manage MCP and REST keys. **More features** expands the current tab until you collapse it, reload, or switch projects. Pending decisions still appear, and existing links still work.

Project administrators can choose **Project settings → Feature visibility → Change display**. Each level includes all features from the levels below it. Select any preset, then use **Show additional features** to add individual tools. For example, a small team can keep Lv.1 Light and add development documents. **Lv.2 Independent verification** adds requirements checks and replay. **Lv.3 Team development** adds documents, decision records, pull requests, and operations. **Lv.4 Governance and audit** shows every feature available to the current role. Projects created before this setting was introduced keep that full view.

Save to change the default for everyone in the project. Other members see the change the next time they open it. Permissions, review rules, AI transfer settings, and public pages stay the same.

Open **Preferences** even if you have no project selected. You can change the language, follow the system theme or choose light or dark, and select a form submission shortcut. These choices are shared by accounts using the same browser profile on this site. Switching languages reloads the page, so save any unsent changes first.

Under **Notifications**, you can enable [desktop notifications](#issue-list-kanban-board-and-notifications) for your own account in this browser. Each account starts with alerts off.

## Creating and Updating Issues

From a saved issue, you can download [the issue and its procedure as JSON, and the report as Markdown](recovery.md#課題を共有する場合).

1. Select a project where you have the issue reporting role and choose **＋ Create issue**. The defaults are Bug and Normal priority. You can save with just a title. Issue numbers are assigned sequentially within each project. You can also choose Feature request, Improvement, or Task.
2. Select the title in the list or Kanban board, or select the number and title and choose **Show details**. You can later record the assignee, due date, target version, milestone, affected version, environment, frequency, expected result, actual result, and steps to reproduce. Choose an assignee who has joined and can view the issue. When updating an issue assigned to someone who has left, select a new assignee.
3. An issue can have one parent. Enter a comma-separated list of issue numbers for dependencies that should finish first. Parent-child relationships and dependencies are checked separately. Both checks reject cross-project references, self-references, and cycles. If an update conflicts, copy your input and reopen the issue.
4. Add comments and attachments to a saved issue. Anyone who can view the issue can download regular attachments. Even the names of confidential logs, recordings, and files are hidden from anyone without explicit permission for the corresponding type. The issue's free-form text is preserved separately from the procedure drafts below.

## Reproducing and Comparing Runs with a Keyboard and Screen Reader

- After login, press Tab at the top of the page to reveal the available navigation shortcuts. Just below an open issue's heading, you'll also find links to **Replay settings**, **Run status**, **Before-and-after comparison**, and other sections. Move with Tab and Shift+Tab, select with the arrow keys, and activate links or buttons with Enter.
- Queueing a replay moves focus to the run status. While your request is waiting or running, press Shift+Tab to return to the cancel button. After canceling, check the status and use **Restore these settings** to queue it again. If you haven't received confirmation that the request was accepted, use **Fetch latest** with the same settings.
- If the connection drops during automatic refresh, the page retains the last known state and reconnects. A live region announces the status, queue wait reason, loss of connection, and recovery. A separate timer shows the remaining time without announcing every second. If an action fails, **Return to action** takes you back to where you were.
- Open **Before-and-after comparison** and select the procedure versions and trials to compare. Difference links jump to the relevant step heading. At widths of 700 CSS pixels or less, the before and after panels stack vertically in that order. Entering a reason and returning the issue moves focus to the decision history. The interface honors the OS or browser reduced-motion setting.

### Usability Regression Tests

The tests use Docker Compose, Chrome, Node.js, and Python. On first use, install the test library with `npm install --prefix artifacts/ui playwright-core@1.66.1`. Run `python -X utf8 ops/ux_test.py` from the repository root. The test uses an isolated Compose environment and a temporary profile, cleaning both up on exit. Screenshots of the synthetic data remain at `artifacts/ux-*.png`.

The tests verify keyboard navigation at 200% zoom in Chrome, recovery after going offline, comparison at a width of 320 CSS pixels, reduced motion, and notifications in the accessibility tree. The replay test cancels a request waiting for a device, and the comparison uses preconfigured manual trials. Actual screen-reader speech is outside the scope of these automated tests.

## Managing Pull Requests from Issues

Go to **Pull Requests** → **Register repository** and choose how to manage it. The default **standalone** mode keeps proposals, conversations, and approvals in Demiglace. In **connected** mode, the GitHub PR or GitLab MR serves as the source of record. Create a pull request from an issue's **Code changes** section and navigate between related issues, the diff, line comments, and verification evidence. Merging leaves the issue open for its own resolution process.

Registration involves no connection or transmission to the Git host. Configure diff retrieval and sending data to the source of record separately. See [Usage, permissions, connection setup, and recovery procedures](pull-requests.md).

## Importing and Linking GitHub Issues

External connections are disabled on normal startup. Users with issue reporting permission can find an unconfigured project's ID under **Issues** → **Import GitHub Issue**. An administrator creates a dedicated configuration directory outside the repository and saves a UTF-8 `<project ID>.json` file for each project. This example grants read-only access to a public repository.

```json
{"repositories":["owner/repo"],"allowPost":false}
```

```powershell
$env:DEMIGLACE_GITHUB_DIR = 'C:/Demiglace/github'
docker compose -f compose.yaml -f compose.github.yaml up -d --build --wait
```

- To keep this configuration, specify both Compose files on subsequent starts. After changing the configuration, select **Refresh** in the UI. The dedicated host directory is mounted read-only in web only. The database backup excludes this configuration.
- If authentication is required, set `token` in the JSON to a dedicated token with issue read access for the target repository. Restrict access to the configuration file on the host and keep it out of source control, screens, and logs. Everyone who can view the project can read the imported source text. Check the project membership before importing from a private repository.
- With issue reporting permission, enter `https://github.com/owner/repo/issues/123` to import it. The external ID is unique within the project. The initial import truncates the title to 160 characters and the body to 8,000 characters and retains the original text separately. Fetching it again updates only the source text, preserving the local title, body, and status. A failed fetch preserves saved content.
- In an existing issue's **Code changes** section, you can add up to 100 total links, including at most one GitHub Issue, plus PRs (`/pull/42`) and commits (`/commit/<40桁のSHA>`). Adding a PR or commit link checks only the URL format and whether the destination is allowed. The MCP `get_issue` tool and the REST integration's issue details return the links in `github` under the same permissions.
- **View diff** opens the current diff on GitHub. With issue reporting permission, use **Check PR** on an allowed PR to fetch its status, base and head branches and SHAs, and the merge commit if it has been merged. For private repositories, the token also needs read access to the PR. Checking again while the same issue is open compares with the last successful check. A failure resets the status to unverified. The audit log records the retrieved identifiers, status, and SHAs. The check leaves the issue verdict and merge decision to their respective workflows.
- In the issue list's **Awaiting merge** view, reporters and verifiers can compare the PR at the last check with the revision covered by the reference checks. In **Assignee and merge order**, reporters can claim the work for themselves or assign it to their implementation AI. Users who also have management permission can set the order and prerequisite PRs. **Reload records** refreshes saved data only. To fetch current data, open the issue and select **Check PR**. See [How verifiers report their results](design/git-review-options.md#統合待ちの照合契約).
- To test multiple PRs together, link them all to the same issue, specify their order, and check each PR. The verifier prepares the candidate in a separate workspace as described in [Combined verification](design/git-review-options.md#複数prの組合せ検証).
- External posting is disabled by default. A single fixed message in Japanese, meaning “This issue is being tracked in Demiglace,” can be posted only when a token with posting permission is configured, `allowPost` is `true`, and a user with both issue reporting and environment management permission confirms the destination and wording. The post contains only the fixed message, with no issue body, evidence, or free-form text. Requests are restricted to the GitHub.com API and redirects are disabled. If a failure occurs before sending, review the details again before retrying. If the result is unknown or sending is interrupted, check GitHub. Resending is blocked to prevent duplicate posts. Fetch and post results are available in the system audit.

Run `python -X utf8 ops/github_test.py` to verify permissions, duplicate handling, posting controls, MCP, and persistence after restart using a dedicated Compose environment and a mock HTTPS API. The tests use OpenSSL and a Python 3.12 test container.

## Usability and Responsiveness Acceptance Tests

The list and each Kanban column display 40 issues at a time. **Show more** moves focus to the first newly displayed issue. Search and filters also cover issues that aren't currently displayed. See [Measurements with five concurrent users and 10,000 issues, and reconnection tests](acceptance-quality.md).

## Information Protection, Stop Conditions, and Integration Acceptance Tests

[Evaluation of 13 past defects and the method for measuring hands-on time](acceptance-value.md).

[Test records for secret handling, recovery after stopping a run, GitHub reimport, and MCP permissions](acceptance-safety.md). If a screen or output file is locked, check the affected item and reason shown in the runner. Once the lock is cleared, check for queued requests and the cleanup status before running again.

## Versioning Reproduction Procedures and Recording Manual Verdicts

Open a saved issue and expand **Edit reproduction procedure and record a manual verdict**. For a manual trial, a person enters the observed results and records the verdict. Manual entry alone starts no device operations, recording, or AI investigation.

1. **Reporters** start with **New procedure draft** and specify the target Git SHA (40 or 64 hex characters) or distribution artifact SHA-256, the build configuration, and the test data SHA-256. Use lowercase hexadecimal for hashes and enter the configuration name. Also record the OS, language, DPI, hardware, tool and AI versions, device configuration, process, window, and recording settings. Keep secrets out of the procedure and put only identifiers beginning with ref: in reference ID fields.
2. The five available operations are opening test data, showing a proposal, rejecting a proposal, interacting with an element, and observing a state. Identify targets by AutomationId, role, or name. Specify the state to wait for, deadline, expected result, defect signature, and whether evidence is required. The procedure format excludes coordinates and shell commands. Each version supports up to 32 steps. At least one step must specify a defect signature that differs from its expected result.
3. **Operators** use **Fetch procedure** to read the draft, review it, and choose **Publish procedure**. Each issue has one shared draft. Conflicting updates or publication attempts return HTTP 409. Published versions are immutable. To make changes, use **Create a new draft from this version**. Publication records the publisher, timestamp, source issue revision, and SHA-256 of the procedure.
4. **Operators** choose **Record actual results and verdict** on a published version and confirm whether the initial state was restored and what environment was actually used. The actual environment is prefilled from the fixed conditions. Update any differences. For each step, record start and end times, the target match count, the wait condition, the actual result, and evidence. Choose evidence from accessible files already attached to the same issue.
5. **Readers** select a version and choose **View** to browse manual trial history. Anyone who can view the issue can read the procedure and actual results, so put confidential material in permission-restricted attachments. The confidential attachment IDs shown in history are filtered by permissions at retrieval time.

| Verdict | Criteria |
|---|---|
| Reproduced | The trial finishes, at least one actual result exactly matches the corresponding defect signature, and all other steps yield expected results or match their defect signatures |
| Not reproduced in this trial | The trial finishes and every step exactly matches its expected result |
| Inconclusive | Any cancellation, environment problem, failure, unconfirmed restoration of the initial state, difference in conditions, missing step, inconsistent order or timing, timeout, missing or ambiguous target, unmet wait condition, missing required evidence, or unexpected actual result. This verdict takes precedence |

Manual verdicts are based on the operator's report and are tracked separately from automated checks on a real device. The published version stores the required number of valid trials and the allowed number of reproductions. Recording actual results alone leaves the issue status unchanged.

The API starts at /api/projects/{project}/issues/{issue}/recipes. GET retrieves the draft and latest published version number, PUT /draft saves a draft, POST /publish publishes it, and GET /{version} retrieves a published version. At /{version}/manual, POST adds a manual trial and GET retrieves the latest one. The number query parameter starts at 1. Issue JSON includes published versions as publishedRecipes.

The [procedure integration test](../ops/recipe_test.py) runs as part of the [full test suite](../ops/verify.py). The [recovery test](../ops/recovery_test.py) also checks published versions, manual verdicts, and permissions for confidential attachment IDs.

## Comparing Evidence Before and After a Fix

1. In the same issue, create a new draft from the published pre-fix version, change only the build hash, and publish it. For manual trials, record the actual result and required evidence for each step. Automated runs save detailed observations during diagnosis. A run is eligible for approval once its observation details have been saved.
2. Under **Reproduction and verification** at the top of the issue, open **Compare evidence before and after the fix and record a verdict**. Select a version and trial on each side and choose **Compare selected runs**. Links for differences in actual results, timing, or evidence jump to the relevant step. Use **View evidence** to open an attachment. PNG, JPEG, WebP, and UTF-8 logs are supported. Permissions are checked again when evidence is opened.
3. For an issue **Awaiting verification**, a user with verification permission enters a reason. Approving completes the issue. Returning it moves it to **In progress**. The decision history records both run IDs, the versions, the verifier, the timestamp, the reason, and the trial totals. After a return, use **Request verification** to restart review.

**Approval criteria.** The defect must reproduce before the fix and every step must match its expected result after the fix. The initial state, execution method, device, AI, and all procedure conditions except the build must match. For manual trials, the comparison uses the reported environment. The post-fix side must use the most recent trial or batch for the specified version and execution method. The server re-evaluates the comparison on approval and blocks it if there is a conflicting issue update or evidence is inaccessible, deleted, or corrupted. An inconclusive comparison can still be returned with a reason.

**Trial counts.** For manual trials, count backward from the selected trial until the required number is reached. For automated trials, count consecutive completed batches backward from the selected batch, including whole batches until the required count is reached. Exclude trials with mismatched conditions or inconclusive results. The results must meet the required valid trial count and stay within the allowed reproduction count. If multiple trials are configured, at least two must match the expected results.

The API is under `/comparisons` in the procedure API. List candidates with `GET /choices?version=2&page=0`. To compare, send the candidates' pick values to `POST /preview` as before and after. To record a decision, send pair, revision, action (approve or return), and reason to `POST /comparisons`. Retrieve history with `GET /comparisons?number=1`. Omit the number to get the latest entry.

## Regression Tests and Possible Recurrences

1. In the original issue's comparison history, a user with verification permission selects **Pin for regression testing**. This saves the approved post-fix published version, procedure SHA-256, run ID, approver, and the user who pinned it. Only approved comparisons are eligible.
2. Under **Reproduction and verification** → **Regression tests and run history**, select the approval number and enter the Git SHA or distribution artifact SHA-256 of another build. Both editing and execution permissions are required. A new version is published with only the build changed. An existing shared draft blocks creation. If a version already uses the same approval number and hash, it opens instead.
3. For the save exception sample, which supports automation, queue a replay. For other builds, use **Open manual record for this version** to record actual results. Entering a hash alone neither fetches nor runs a build.
4. In the original issue, review actual results for all cases and the verdicts recorded when automated replays released their resources, newest first. Use **View evidence** to open an individual trial. Environment differences, missing required evidence, and cancellations cannot yield a pass. Later trials that fail to reproduce the issue leave earlier possible recurrences in the history.

When the same symptom recurs, the assignee is notified if they can view the issue. If there's no assignee or the assignee lacks access, the reporter is notified if they can view the issue. If neither is eligible, only the issue history is updated. Notifications are sent per manual trial and at most once per automated replay batch. A person decides whether to reopen the issue. Pinning, creation of verification versions, verdicts, and notifications are recorded in the audit log.

## Replay Queue

Open an issue with a published procedure and choose the procedure version, target device, and trial count under **Reproduction and verification** at the top. Check the required capabilities, when the device last connected, what data can be sent, and the time and recording size limits. Once a device is selected, only that device can run preflight checks or execute the procedure. Deregistering it leaves the request without an automatic fallback device.

| Execution mode | What to check before queueing |
| --- | --- |
| Replay only | Runs the registered operations and evaluates the result without AI. |
| Replay and investigate with AI | Choose a device with registered AI. The device analyzes the save exception sample's diagnostic result locally. |
| Verify a fix | Select the post-fix procedure version and the earlier published version as the pre-fix procedure. The server checks that only the build hash differs and records this in the request. Compare completed runs from the top of the issue. |

The Windows runner automates only the pinned save exception sample. Kudaki, Kata, and STREAM DIRECTOR support preflight checks only and remain queued for execution. The same target restriction applies in fix verification mode. The runner has no facility for launching arbitrary builds.

While a batch is active, the open page refreshes its status about every 2.5 seconds. After reconnecting, it resumes showing the same batch. Reopening the issue prioritizes your in-progress procedure version. **Fetch latest** applies to the displayed version. The person who queued the batch can use **Cancel this batch**. Use **Previous batch** and **Next batch** to browse history. **Restore these settings** restores the original settings, including the trial count. **Run once more with the same settings (1 trial)** immediately queues one trial with a new request ID. It keeps the device, AI, and pre-fix version from the previous run. If the device was deregistered, the request isn't reassigned.

- The default is one trial. Published versions explicitly marked as safe to reset can request up to 10 trials, with a total execution limit of 24 hours. Requests expire 24 hours after acceptance. The queue supports up to 32 batches and one active run across the system. You can submit another batch for the same version after your current one finishes.
- Canceling a queued batch takes effect immediately. For an active run, cancellation requests a stop, and the next trial waits until resource release is confirmed. Initialization, resource recovery, or cleanup failures stop consecutive trials. The UI shows the outcome, reproduction verdict, recovery, and cleanup separately.
- To submit a request, POST to `/{version}/queue` under the published version with a request ID (requestId), published version hash (digest), and trial count (count). If the response is interrupted, GET the same URL with `?requestId=` to check your request. Resending an identical request returns the same batch. Changing its contents returns 409. Submitting again after completion creates a separate batch. GET with `?number=` retrieves a batch by acceptance order within the version, starting at 1. Cancel with POST to `/{version}/queue/{batch}/cancel`.
- SilverHamu traffic shares the existing concurrency limit. Only queue transactions are retried, at most twice, on explicit sql_host_busy or conflict responses. Device operations with an unknown outcome are never resent.
- The [queue test](../ops/queue_test.py) simulates device responses using internal commands in an isolated environment. An execution lease lasts 30 seconds and must be renewed before it expires. If the connection drops and the lease expires, the run waits for confirmation of resource release. Reassignment stays blocked until cleanup is reported under the same lease. Restoring a backup cancels queued requests and puts active runs in the release-confirmation state. Emergency stop and administrator reconciliation of leftover resources are planned for later.

## System Audit

1. A membership administrator invites a separate user with only the **System auditor (standalone)** role. Set an expiration date and time if needed. Remove all confidential attachment permissions.
2. The auditor logs in and accepts the invitation. Under **Permission change history**, review who invited whom, who joined, and any permission changes, removals, or expirations.
3. The operation journal shows 40 events at a time, newest first. Filter the displayed page by target ID or username. Trace a replay from the requester, issue, procedure version, and batch in queue.submit through the device and run ID in run.claim, the verdict in run.diagnosed, and the resource release outcome in run.released. The system actor identifies events recorded by the server. Device executions also include the device ID.
4. Use **Export all as JSON** to save the verified operation journal and membership history. The export request itself is recorded in the next entry. Store the plaintext file in the auditor's storage area and keep a separate record of when it was retrieved, the entry count, and the first hash.

Permission history uses the existing membership change records. The operation journal records events after its introduction, including issue changes and exports, procedures, queue requests and cancellations, device registration, evidence access, protection and deletion, pre-transmission checks, and in-project permission denials (403) for members. It excludes issue bodies, file contents, debug variables, registration codes, and authentication keys. Login failures, direct host operations, and general page-view history are outside its scope.

For GET `/api/projects/{id}/journal`, pass the previous page's next value as before. POST `/api/projects/{id}/journal/export` exports all entries. The operation journal chains sequence numbers and the previous entry's SHA-256 and stops verification if an entry is missing or mismatched. Membership history is versioned separately and lies outside this verification. The journal alone cannot detect a database administrator recreating it in full or rolling it back to a backup. External preservation, retention management, and verification against specific auditing standards require separate arrangements.

## Preflight Checks on Windows Devices

An environment administrator opens **Windows device registration and preflight** in the project. Register each device once and run checks locally as needed. Preflight checks leave Windows apps unlaunched and involve no AI transmission or recording.

1. Run the following on Windows with Python 3.11. Obtain the certificate from your own Docker environment.
2. Select **Issue registration code** and paste it at the device prompt. The code is single-use and valid for five minutes. Issuing a new code invalidates the old one. Closing the screen hides the code.
3. Use the displayed device ID in the example check below. If using a different port, supply the same HTTPS address to both commands with `--server`.

```powershell
python -m pip install -r runner/requirements.txt
docker compose exec -T web cat /vault/server.pem | Set-Content -Encoding ascii demiglace-local.pem
python runner/device.py pair --cert demiglace-local.pem --name 開発機
```

```powershell
python runner/device.py probe --cert demiglace-local.pem --device <端末ID> --product kudaki --repo C:\Git\Kudaki --fixture <テスト用ファイル>
```

4. Select **Refresh device list**. Review the response time, batch ID, and items that need attention. The screen shows the last preflight result for reference. Execution authorization is handled separately. Use **Deregister** on devices you no longer need to reject subsequent connections. Each project can have up to 16 registered devices.
5. You can also check a device without a queued run. Supported targets are `kudaki` (27650), `kata` (7345), and `vara` (58632). The check looks up the first waiting batch whose procedure process name matches the target, ignoring case and the .exe extension.

**Verification and isolation.** The runner extracts the commit to a temporary workspace only if HEAD in the trusted local repository matches the procedure's Git SHA. Uncommitted changes are excluded. It verifies the SHA-256 of the single test file before copying it. It creates an empty dedicated directory for the working profile and deletes the entire workspace after the check. The checks use the current OS permissions and leave the actual app's profile in place. Distribution artifact hashes and missing inputs require review.

**Scope of checks.** Only one preflight check can run at a time in the interactive session. It checks the SDK, VS installation, vs-mcp connection and tool list, input desktop, existing processes, Kudaki single-instance protection, fixed ports, audio input and output enumeration, and D3D11 hardware device creation. These checks cover enumeration and device creation, with no guarantee about specific audio hardware or sound quality. Existing apps are left running, and the checks make no input actions.

**Authentication.** The device connects outbound over HTTPS. Its P-256 private key is protected with Windows DPAPI under the current user and stored by device ID in %LOCALAPPDATA%\Demiglace\devices. The device signs and sends its device ID, target, timestamp, batch, and verified items. The server rejects timestamps at or before the previous one, clock differences of more than 60 seconds, and deregistered devices. Restoring a backup invalidates registrations and unused codes, so register again with the new certificate.

Run the [Windows unit tests](../runner/test_windows.py) with `python -m unittest discover -s runner`. The [registration and deregistration integration test](../ops/device_test.py) and the recovery test require cryptography from runner/requirements.txt.

## Recording a Synthetic App's Save Operation with Windows Kit

This synthetic test uses Windows x64 with a Japanese UI at 96 DPI. Unlock the desktop for interaction and recording. For distribution instructions on a real machine, see the [design notes](design/aws-desktop.md).

### Starting from a Local Distribution

Have the distributor-verified `artifacts/windows-kit-e1c317586b07.zip`, Rust, and CPython 3.11 x64 ready. These commands are for a new Compose project dedicated to local testing. The distribution artifact is mounted read-only in the Web container only when the distribution configuration is explicitly enabled.

```powershell
python -m venv artifacts/kit-runner-env
artifacts/kit-runner-env/Scripts/python.exe -m pip install -r runner/requirements.txt
python -X utf8 ops/windows_kit_portable.py
docker compose -p dg-kit-local -f compose.yaml -f compose.windows-kit.yaml up -d --build --wait
```

1. On the PC hosting the distribution, open **Windows devices** at `https://127.0.0.1:5188/members.html`. With environment management permission, choose **Issue registration code**, then **Get Windows Kit launcher**.
2. Extract the ZIP, open `Start-Demiglace.exe`, and enter the registration code within five minutes. The launcher uses the Windows versions of curl.exe and tar.exe. At least 2 GiB of free space is recommended. If retrieval fails, issue a new code.
3. The kit registers in the user's `%LOCALAPPDATA%\Demiglace\WindowsKit`. On first run, it waits up to 10 minutes after registration. On later runs, use `Run.exe` in the same folder. Deregister from the device screen and manage the files on the device separately.

The launcher is unsigned. Windows distribution policy may prevent it from running. Distribution to another PC or to the cloud is currently unsupported.

If recording or preflight is forcibly terminated, the next launch checks the user's `%LOCALAPPDATA%\Demiglace\Trials`. It cleans up only folders that match the trial records and are no longer in use. If you see **Cleanup pending**, check the displayed ID and the [cleanup criteria](design/aws-desktop.md). Registered device keys and distribution ZIP files are retained.

### Queueing a Replay

The original development workflow is also available. In that case, register the device first with Python, the dependencies from runner/requirements.txt, the runner and ops directories, and the pinned ZIP available locally.

1. In the issue's **Reproduction procedure** section, choose **Windows recording sample**, save the draft as provided, and publish it.
2. In **Reproduction and verification**, select the registered device, enter the trial count, and choose **Queue replay**. This workflow requires an explicitly assigned device and is limited to the sample, with AI investigation unavailable.
3. With the distribution, queue the replay while the launcher is waiting. With the development workflow, run the following command on the device. Both exit after processing one batch.

```powershell
python runner/device.py windows-kit --cert demiglace-local.pem --device $deviceId --wait 120
```

4. Open each recording from the trial history. Viewing requires permission to access confidential video. The extracted workspace is removed after each trial. Device registration and the distribution ZIP remain. Recordings count toward the existing storage quota and follow the retention policy.

## Reproducing the Save Exception in VS 2026

You need a paired Windows device, a Japanese UI, a dedicated desktop at 96 DPI, .NET 10, and VS 2026 Community with vs-mcp installed in the Exp profile. Use Start-IsolatedVs.ps1 and Stop-IsolatedVs.ps1 from the adjacent Unofficial-VS-MCP repository.

1. Under **Edit reproduction procedure and record a manual verdict**, choose **Save exception sample**, then save and publish it. Only the recording settings and permission for consecutive runs may be changed if needed. If the issue has a shared draft, leave it in place.
2. Run the following on the registered device. It claims only the first waiting batch in the specified project that matches the template. The maximum wait is 600 seconds. If the request is already queued, you can omit the wait duration.

```powershell
$deviceId = Read-Host "登録済み端末 ID"
python runner/device.py save-demo --cert demiglace-local.pem --device $deviceId --wait 120
```

3. Select **Queue replay**. Once it finishes, choose **Fetch latest** and check the InvalidOperationException at line 28 of Program.cs, the permitted stack frames, the empty-title check, and the resource release outcome.

The source, project, and solution hashes are pinned, and the build runs in a temporary workspace. In a dedicated VS instance, the runner verifies the target process, window, focus, and that exactly one button matches. It uses UI Automation InvokePattern to invoke the button once. Coordinate input, arbitrary expression evaluation, and additional breakpoints are excluded. Automatic retries are disabled for the app and build. If ownership cannot be verified, the run waits for release confirmation. Kudaki, Kata, and STREAM DIRECTOR still support preflight only.

### Verifying the Fix and a Recurrence with the Same Save Operation

With the updated Windows runner, change only the build hash of the save sample. Calculate each hash from the actual bytes of that version's Program.cs. Only the three bundled source variants are supported. Use the updated runner for the fixed and recurrence variants.

| Version | Build hash | Expected observation |
| --- | --- | --- |
| [Defective variant](../experiments/agent-poc/Fixture/Program.cs) | `cf0db4ff4db9d9c057f35d92754c98f4594c0ece91bad1f6f9b1a402a85b8296` | Saving throws an exception. AI investigation is available for this variant |
| [Fixed variant](../experiments/agent-poc/variants/fixed.cs) | `f4885cd9d113c9c9079b2f0c4b412f5bd21ac906db6fa7e8f1b651d22865f98a` | An empty title becomes “Untitled” and the save button in the same window reads “Saved” |
| [Recurrence variant](../experiments/agent-poc/variants/recurrence.cs) | `8e83de89246b8e89c5c31ecf4c1ff58fdfb5e988d24893f80721539e7be38450` | The same exception recurs during save, and the dedicated sample process exits abnormally |

Run the defective and fixed variants on the same device in **Replay only** mode. Pin the procedure approved through comparison for regression testing, then create a published verification version using the recurrence hash. For the recurrence variant, the runner verifies the exception location and target process, continues the debugger, and confirms that the process disappears and the sample returns code 70, which it uses only when the target's unhandled exception causes it to exit. Screen updates pause while the debugger is stopped, so the footage leading up to the exception may appear as a partial recording.

### Kudaki Acceptance Test

[Results and rerun instructions for saving, focus, and rejecting a test proposal](acceptance-a03.md). The test checks for conflicts with an everyday instance and verifies a synthetic document using a temporarily extracted, pinned version of the WPF test.

### Kata Acceptance Test

[Checking detection results, proposed changes, and protection against unauthorized use](acceptance-a04.md). The pinned Kata version reads a synthetic solution and a separately prepared change proposal. The test verifies the target type, warnings, diff, and original file hashes.

### STREAM DIRECTOR Acceptance Test

[Routing a simulated audio source, measuring its levels, and rerunning the test](acceptance-a05.md). The record describes the build adjustments made to a temporary copy and identifies which checks require real WASAPI and GPU hardware.

### Kata Read-Only Check

`python -X utf8 ops/kata_readonly.py` returns a single JSON result from checking two versions of a synthetic solution with the pinned Kata version. It accepts only the predefined paths and makes no calls to propose or apply changes. To exercise Demiglace's delegation, submission, verdict, and audit workflow as well, use `python -X utf8 ops/flow_test.py --kata`. See [Run conditions and scope](design/acceptance-followup.md#kata-読み取り専用検査の自己開発).

### Testing from a Self-Development Decision Through a Revision After an Incident

Run `python -X utf8 ops/flow_test.py --governed` in the same physical Windows environment used for the save sample. It creates test accounts in a dedicated Docker environment and verifies the defective and fixed variants in order in Visual Studio. Registering a public release and reporting an incident are simulated. The test makes no external distribution. It includes a wait of up to about one minute to check expiration and verifies the records after restart, deletion of test recordings, and expiration. The test environment and recordings are removed on exit. See [Verification scope and remaining acceptance criteria](design/acceptance-followup.md).

### Save Sample Acceptance Test

To reproduce the [test results](acceptance-flow.md), use the VS environment above, dependencies from runner/requirements.txt, FFmpeg and ffprobe, `qwen3.5:2b` in local Ollama, Chrome, Node.js, and the same Playwright version as the usability test. With the screen unlocked and the dedicated Exp environment available, run `python -X utf8 ops/flow_test.py` from the repository root. This launches VS and causes the recurrence variant to exit abnormally twice. The Compose project created for synthetic data is removed when the test ends. Check recording expiration, quota overruns, permission denials, and similar cases separately with `python -X utf8 ops/verify.py`.

## Replaying and Investigating with AI

This workflow is for the save exception sample only. Pair a Windows device and install the recording dependencies in the same Python environment described above. In Ollama on the device, prepare a local model that supports structured output and `think=false`. Use this only in a trusted local environment that sends no data to external services. Testing used `qwen3.5:2b`.

1. On the device, register a model shown by `ollama list`. Each device supports one registration. Registration pins the model digest. Registering again or removing the registration invalidates requests tied to the previous registration.
2. The `save-demo` command below waits for one batch. On the issue's published version, choose **Refresh devices and AI**, switch to **Replay and investigate with AI**, and check the target device and registered model. Select **Replay and investigate with AI**. The chosen device replays the sample in VS and begins local inference after VS exits. Start the runner again once it finishes waiting or processing the batch.
3. Choose **Fetch latest** to see the results. The debugger observed the failure location and stack for step 1. The possible cause, open questions, and next verification steps come from the AI. Evidence links take you back to the observations. The report leaves the reproduction verdict and issue status unchanged.

```powershell
python runner/device.py register-ai --cert demiglace-local.pem --device $deviceId --model qwen3.5:2b
python runner/device.py save-demo --cert demiglace-local.pem --device $deviceId --wait 120
# 登録を解除するときだけ実行
# python runner/device.py remove-ai --cert demiglace-local.pem --device $deviceId
```

Inference connects only to `127.0.0.1:11434`, with proxies and redirects disabled. Model input is limited to the save operation, exception name, line number, permitted stack frames, and whether the title was empty. Issue bodies, recordings, secrets, and arbitrary variables are excluded. The model has no tool access or approval authority. Anyone who can view the issue can also read the report. The device signature links the report to the trial, and registration, analysis, results, and removal are recorded in the audit log.

Investigation takes up to 60 seconds within the replay deadline. If the response format is invalid, the request times out, the model changes, or the connection fails, the run shows that there is no report. Reports submitted after cancellation or permission revocation are rejected. Inference already running locally may continue briefly after its response is discarded. AI starts only after diagnosis is complete.

## Reproduction Rate and Trial Comparison

Select a published version at the top of the issue and open **Reproduction rate and trial comparison** in the run history. Automated replays and manual trials are counted separately. Automated replays are grouped by device, registered AI, and the baseline version for fix verification. The published version pins the build, initial data, device configuration, and recording settings. To compare the overhead of recording, publish a separate version with recording disabled.

- The reproduction rate is the number of reproduced trials divided by the sum of reproduced and not-reproduced trials. For example, 2 reproduced, 6 not reproduced, 1 inconclusive, and 1 canceled give 2 / 8 (25%). If there are no valid trials, the UI shows **No trials with a conclusive verdict**. Requests canceled before a trial starts and remaining trials that haven't started are excluded.
- Filtering by verdict leaves the overall rate unchanged. Use **View details** to inspect each trial's observations and evidence. The totals reflect the last refresh. Use **Refresh totals** to include later trials.
- Use **Compare reproduced and normal trials** to see the actual results, durations, and available evidence for two runs under the same conditions. Confidential logs from the integration API appear only if they were saved with the associated run ID. If both runs have viewable MP4s and operation timestamps, the videos can play together from the start of step 1 in each recording. Viewing alone leaves the queue, device, and AI idle.
- If consecutive runs are enabled for the save exception sample, a batch can contain up to 10 trials. Each trial gets a fresh dedicated workspace and VS instance. The device that originally claimed the batch can claim only the remaining trials in that batch. After cancellation, initialization failure, or unconfirmed resource release, the next operation stays blocked.

## Watching Reproduction Recordings

1. On the device, install pywin32 into Python with `python -m pip install -r runner/requirements.txt` and put ffmpeg with libx264 support and ffprobe on PATH. Publish a new **Save exception sample** procedure with recording enabled. This leaves previously published versions' settings intact.
2. In membership management, grant viewers permission to read the issue and access confidential recordings. Project creators also need permission to access confidential recordings. Auditors cannot access the recordings themselves.
3. After the run, use **Fetch latest** or **Previous batch** on the published version, then choose **Watch recording**. **Go to step 1: Save** seeks to the start of the operation. The exception location and verdict appear above the video. Watching or seeking does not rerun the trial. The mouse pointer is absent because UI Automation invokes the save button.
4. Under **Evidence protection, quota, and pre-transmission checks**, select the same evidence ID to extend its protection or delete it with a reason. Expiration and deletion remain visible in run history. Permissions and expiration are rechecked at viewing time. Permission changes cannot recall recordings that have already been downloaded.

Recording is limited to the hash-pinned 360 × 180 WPF sample. A separate process uses PrintWindow to capture it, verifies the target PID, window, title, and dimensions, and blacks out the top 32 pixels. The capture excludes the rest of the desktop, other windows, dialogs, and audio. Frames are protected on the device with DPAPI. After the verdict, the frames are converted to silent H.264 MP4 (8 fps, up to 30 seconds and 1 MiB) and checked. The recording is uploaded in a signed HTTPS request and stored by run in the existing encrypted evidence store. These limits apply to the video payload before transport encoding.

If a debugger stop or cancellation interrupts frame capture, the captured portion is kept as a partial recording. Recording failures and exception reproduction verdicts are recorded separately. If communication with the server also fails, there is no recorded receipt. Arbitrary region masking for other apps and cloud recording are currently unsupported.

The [recording integration test](../ops/movie_test.py) requires ffmpeg. Run the Windows unit tests with `python -m unittest discover -s runner`.

## Issue List, Kanban Board, and Notifications

In the selected project, search by number (for example, #12), title, reporter, assignee, target version, or milestone. Space-separated terms are combined with AND. Issue bodies, comments, and attachment contents are excluded. The list and board share status, assignee, priority, and type filters. Issues are sorted by number, newest first. The list refreshes automatically. Use **Refresh issues** to request a fresh copy immediately.

**Change status** uses the same API from the list, board, and detail view. It works with Tab and Enter. If the revision conflicts, the API returns HTTP 409. Review the changes before trying again.

| Current status | Action | Required role | Result |
|---|---|---|---|
| Open | Start work | Reporting | In progress |
| In progress | End investigation | Execution | Notifies users that the investigation ended and keeps the current status |
| In progress | Request verification | Reporting | Awaiting verification |
| Awaiting verification | Return | Verification | Records the reason and moves the issue to In progress |
| Awaiting verification | Approve and complete | Verification | Re-evaluates the fix verification candidate, saves comparison history and the reason, and completes the issue |
| Awaiting verification | Confirm and complete | Verification | Records what a person verified and completes the issue |
| Any status except Completed | No fix needed, Duplicate, or Difficult to reproduce | Verification | Completes with a reason and tracks the outcome separately from fix verification |
| Completed | Reopen | Reporting | Moves the issue to In progress and retains the previous closure reason in the revision history |

A person can record when an investigation ends. Projects may also configure a single transition when an assigned agent reports zero remaining effort. See [workflow options](design/issue-flow.md) (Japanese). Manual verification has its own completion record, separate from successful automatic replay or approval of a before-and-after comparison. Approval based on evidence is shown as **Approved by evidence comparison**.

**Notifications** are per project and per user. Recipients include the reporter and assignee, the previous assignee on reassignment, and verifiers when verification is requested. Users with read permission also receive notifications for their own actions. Each recipient receives one notification even when holding multiple roles. Notifications are saved in the same SilverHamu transaction as the issue change. While the page is visible and the notification panel is closed, the page fetches notifications every 30 seconds. While the panel is open, use **Latest notifications** to refresh it. **Mark all as read** applies only through the highest retrieved notification number, so later arrivals stay unread.

**Desktop notifications** are optional. In **Preferences → Notifications**, turn on **Desktop notifications**, allow site notifications in your browser and select **Send test notification**. If the alert does not appear, check both browser and operating system notification settings.

Keep a signed-in tab open on the project you want to follow. Demiglace checks for new unread notifications about issues, pull request reviews and document proposals every 30 seconds, even in a background tab. A sleeping tab or device can delay alerts. Closing the last tab for that project stops them. Alerts omit names, titles and message text. Selecting an alert opens the relevant item or your inbox when possible and leaves unsaved work in place. Displaying an alert does not mark it as read.

### Separate AI and human reviews

The default workflow above supports manual review. Project administrators can select **Project charter** → **Edit state transition diagram** → **Show separate AI and human review statuses**. The workflow must allow a return from review to work in progress.

- A queued check stays in the waiting state. When the configured runner starts, the issue enters AI review. An authorized PMO acceptance can close the issue once every requirement passes and the evidence and completion conditions hold. A reference check by itself cannot close it.
- Failed checks, insufficient evidence and interruptions return the issue to the implementer with a reason. If the implementer has lost access, reassign the issue. A missing mandatory initial tag blocks the return until triage.
- A human review starts when an eligible reviewer takes it. Only that reviewer can complete or return it. Releasing the review or losing the required role puts it back in the queue.

For projects with public sharing controls, a product owner can select **Open external AI settings** beside a blocked check. Review the fields, select the consent checkbox and choose **Preview change**. Check the preview, confirm it and select **Approve external AI access**. This grants external AI processing for the issue across eligible workflows. It leaves the public selection unchanged. Request the check separately. [Review rules and API fields](design/issue-flow.md#レビュー中の状態を分ける) (Japanese).

## Responding to incidents

Project members can open **Operations → Incidents** to see the impact, response history and remaining work. You can report an incident without a monitoring service.

1. Select **Report incident**. Enter the service, environment, severity and responder. Describe who is affected and which actions fail. The detection time uses your local clock. Leave the start time blank if it is unknown.
2. Add observations such as the number of failed checks. Keep credentials, personal data and internal addresses out of the report. An existing attachment ID can point to evidence in this project. Each viewer still needs permission to download the original file.
3. If you know the affected release, enter its exact tag. When the tag is in the project's release register at the time of reporting, the detail page links to the release issue and the release trace links back to the incident. Unmatched versions stay explicitly unlinked.
4. Share the incident URL with your team. Any member with write access can report an incident. A responder with write access or a project manager with both manage and write permissions can update it. Use **Hand over** to change the responder, including when the previous one has lost access.
5. Choose **Start response**, then record any mitigation. Select **Confirm recovery** when the service is working again. You can confirm recovery directly from an active response. If the problem recurs after mitigation or confirmation, choose **Record recurrence**. Each step keeps the author, time, responder and evidence in chronological order.

Use **Unresolved** to find ongoing outages and **Follow-up due** to review work after recovery. Both filters work with service search and **Assigned to me**. Record **Finish follow-up** once you have checked the investigation and permanent fix. Linked development issues retain their own status.

If someone updates an incident while you are editing it, keep a copy of your note and reload before retrying. After a lost connection you can safely resend an unchanged form.

### Linking an investigation and its fixes

In **Operations → Incidents**, open the affected service and expand **Investigation and permanent fixes**. The responder or a project administrator with write access can create an issue or look up a number in the current project. Check the title, state and target version before linking. Choose **Investigation** for a shared cause and **Permanent fix** for each change. Record the reason and any reproduction conditions. On a public project a permitted publisher can review and publish the issue title. Reasons, conditions and operational logs stay in the project. Someone without publishing permission can only create a project issue here.

From a linked issue, open **Incidents and investigation history** to see the affected versions, environments and reproduction conditions. Follow the incident number for the original response timeline and the evidence you may access. From the incident, open the issue number for the work log and detailed checks. Each card shows the current assignee, hours left, target version and the revision of the latest verdict. An **Outdated** result describes an earlier revision.

A confirmed recovery can still have outstanding work. Complete each fix through the usual issue workflow. The responder can close the follow-up only when all linked issues have reached an end state. Reopening a fix puts the follow-up back on the list without reopening the service incident. Removing a link requires a reason and keeps both histories. Each side supports up to 64 active links.

### Reviewing evidence and preventing a recurrence

Open **Analysis and prevention** on an incident. Enter a sanitized observation or choose specific lines from an attached UTF-8 log. **None** is the default for logs. A log needs the separate log permission, must be available and can be at most 64 KiB. Choose up to ten lines (2,000 characters). The selected text is checked locally. Leave out credentials, personal information and other sensitive values.

The analysis runs in the application without an external model. It separates observed signals, possible causes, counterexamples and checks. The latest recorded application or rollback in the preceding 30 days for that service and environment is a clue. Compare the versions. Local term matching ranks up to five earlier recoveries using the symptoms and affected scope. An operator can exclude a false match and restore it later. The score measures text overlap. Establish the cause independently.

A repeated symptom with an earlier recovery procedure leads to suggestions for a lasting fix, a regression test, a monitoring change and a runbook update. The responder or a project administrator with write access records a decision and reason. This does not confirm a cause, change the incident status or execute a fix. Temporary monitoring input and log extracts are cleared when the panel closes. Decision history stores the rationale and evidence references. Decisions made with a log require continued access to that log.

## Managing changes and operational checks

Open **Operations → Changes → Request change**. Enter a service, environment, version and issue number. **Check issue, release and CI** retrieves the current issue revision. If there is a matching release in the project ledger, select a successful CI run for its exact artifact. This lookup respects repository access. For an unregistered version, include verification evidence directly in the request.

1. Assign a responder, choose the planned local time and describe the change and its effect. Add verification results, notification teams, rollback conditions, rollback steps and the checks to perform after rollout. The local release assistant lists gaps that prevent approval. It checks the records, while a person evaluates the evidence.
2. To reuse a code explanation, supply the current approved document proposal number and the answer number. Check the cited source, lines, example, test and limitations against the target build. The link identifies the explanation chosen by the requester. It does not verify that the excerpt came from that build. No code is sent to a model during this lookup.
3. A member with approval rights records change approval. A member with environment access and project read access then records the go decision. A new issue revision, a change to the version, a loss of the approval or a membership update after the go decision requires a fresh check. Revise and resubmit to start a new edition. Existing entries stay in the history.
4. The responder or an administrator with write access records the result of an operation performed separately. Record the actual version, any failed application or rollback and a separate operations check of the observed version. A deferral leaves a dated record. Each action requires a reason. These records do not deploy code, contact teams or operate infrastructure.

Follow the issue number for development work. Related incidents share the service and environment and either the version or the linked issue. Investigate the cause separately. From the incident, expand **Changes for the same version** for the reverse lookup.

## Reading Git runbooks

Open **Operations → Runbooks** to look up a service and environment. Markdown lives in Git. Demiglace stores the approved edition for outages and keeps the chapter that an operator used. The editor, merge and branch permissions stay in Git.

Create a separate configuration file for [the read-only exporter](../ops/git_documents.py). The six entries select operations design, routine tasks, incident response, maintenance, infrastructure and disaster recovery.

```json
{
  "mode": "runbooks",
  "project": "<project UUID>",
  "repository": "/srv/repository",
  "label": "Operations",
  "remote": "origin",
  "target": "main",
  "proposal": "manual-update",
  "paths": {
    "design": "manuals/design",
    "routine": "manuals/routine",
    "incident": "manuals/incidents",
    "maintenance": "manuals/maintenance",
    "infrastructure": "manuals/infrastructure",
    "recovery": "manuals/recovery"
  }
}
```

1. Use separate roots. Place each chapter under `<service>/<environment>/`, for example `manuals/recovery/Order/prod/restore.md`. You can supply 1–96 chapters in total. Include a single line such as `Versions: v1.0, v1.1` within the first 12 lines to specify exact versions. An unspecified or ambiguous version gives **Applicability unknown**. Only export content suitable for project readers. Keep credentials out of the files.
2. Omit `remote` for a local repository and `proposal` when no candidate branch exists. Run `python ops/git_documents.py runbooks.json /path/to/export`. Mount the export directory read-only with the [Git document Compose override](../compose.git-documents.yaml). The file named `<project UUID>.runbooks.json` is separate from the development documents. An operator may add `--interval 300` to refresh the export every five minutes.
3. Compare the working branch and the target in **Runbooks**. After merging in Git, the PM and PO with project read access must each check all chapters and approve the same target commit. Review again if the source, configuration, commit, or role term changes. A fetch failure or a snapshot older than 15 minutes activates the saved copy, including its original fetch time. A proposal is never used as recovery guidance.
4. Open the latest development document proposal and select **Check operations impact in runbooks**. The local impact assistant looks for changes to backup, restore, monitoring, rollback and communications in the reason and changed lines. Expand each topic to review the matched terms, candidate chapters and why they matter. You can also inspect topics for which a match is missing. Unsafe inputs are excluded.
5. From an incident, open **Recovery guidance and approved runbooks**. The recovery assistant looks up approved chapters for the exact service and environment. Review the affected version, quote and prerequisites. Choose **Record this reference in the incident history** to save a citation. Reopen a citation after another merge to see the original commit, path and text.

Both assistants use local term matching and TF-IDF similarity. They can miss relevant text or suggest an unrelated chapter. The operator verifies the guidance and decides how to respond. No data is sent to an external model and no Git write or recovery command is executed. Project AI suspension leaves approved chapters and citations readable.

## Startup Order and Storage

1. On first startup, init generates random tokens in credentials. The non-root processes subsequently access them read-only.
2. SilverHamu opens the database volume and starts SQL Host. The database binds only to loopback in the shared network namespace. This internal connection is unencrypted. Only the trusted Web and Worker services connect with the same credentials. Only Web is published on the host, on 127.0.0.1.
3. ASP.NET Core verifies [migration history and definitions](../src/Store.cs), then applies pending migrations in order, using a single transaction for SQL changes and history. Append new migrations to the end and leave existing ones intact. An unknown version or hash mismatch stops startup.
4. Worker writes a check file to the private evidence volume, compares it with the SHA-256 in the database every 30 seconds, and saves the time of a successful check. Web mounts evidence read-only. The current check covers one test file. Integrity checking for all attachments is still pending.

5. The project API stores personal key digests, memberships, projects, and change history in the SilverHamu KV namespace demiglace/v1/. Membership data, per-user indexes, and audit records are updated in the same transaction. A project revision number rejects stale operations. This setup is intended for small teams and stores memberships with the project record.
6. Issues use the same KV namespace. With project ID and issue UUID as keys, the latest content, per-revision history, and number index in pages of 40 are updated in the same transaction. The application checks references and cycles when saving. The issue picker reads all index pages, and issue details fetch the full comment and attachment histories. Performance at larger scales remains unverified.

Web allows two concurrent connections and waits up to 100 ms for admission. The project API also serializes requests at an earlier stage and waits up to one second. Exceeding these limits returns HTTP 503. Worker processes one item at a time. Multiple replicas are currently unsupported. In /api/status, busy counts status requests rejected at admission and requests counts all status requests, including /health. The worker field reflects successful checks in the last 75 seconds. Use docker compose ps for the latest container state.

The default retained memory is 512 MiB and the buffer is 128 MiB. Set RETAINED_BYTES and BUFFER_BYTES to change them. The UI and Worker logs warn when retained memory reaches 80%. This metric is tracked separately from disk space and total container memory.

## REST and MCP Integrations

Open **Integration keys** in the project and specify a name and validity period for each connecting client. Copy the key when it is issued, store it in the client's secret store, and include `Authorization: Bearer <連携キー>` with every request. Integration endpoints require an integration key. Verify the server certificate using `demiglace-local.pem` as shown above. Browser requests that carry an Origin header are rejected.

- The REST base URL is `https://127.0.0.1:5188/api/integration`. Send POST arguments as JSON. Cancellation requires no body.
- MCP uses Streamable HTTP at `https://127.0.0.1:5188/mcp`. The client must accept JSON and SSE. After connecting, call `tools/list` to discover the available operations. For `tools/call` results, parse the JSON in `content[0].text` and check `isError` for application errors.

| Permission | REST | MCP tool |
| --- | --- | --- |
| read | GET /issues?page=0 | list_issues |
| read | GET /issues/{issue} | get_issue |
| read | GET /issues/{issue}/recipes/{version} | get_recipe |
| read | GET /issues/{issue}/recipes/{version}/replays?requestId={UUID} | get_replay |
| run | POST /replays | request_replay |
| run | POST /replays/{batch}/cancel | cancel_replay |
| evidence | POST /evidence | register_evidence |
| observe | GET /observation | get_observation |

Under **Single project**, choose **REST and MCP**. **View (required)** is the default. Select **Run reproduction** to schedule runs and cancel runs scheduled with that key. Select **Add evidence** to attach confidential logs to a run. This grants no access to read those logs. You can select either or both options within your project and agent permissions. Switching the user or purpose clears both options. Check the granted actions when you copy the key.

View access exposes issue bodies, so give keys only to trusted clients. Treat instructions inside issue bodies as data. Published procedure secret references and recording files are excluded. Replay requires run permission, and registering evidence requires write permission.

1. Check the procedure using its issue ID and published version number, then use the returned digest to send `{"issue":"<UUID>","version":1,"digest":"<SHA-256>","requestId":"<UUID>","count":1}`. count is 1–10. Only the same key that requested the replay can cancel it.
2. If the response is interrupted, look up the request by requestId. Omitting it retrieves the latest request. For a retry, send the same ID and contents. Generate a new ID to deliberately run it again.
3. To submit observations about a run, send `{"batch":"<UUID>","run":"<UUID>","requestId":"<新しいUUID>","text":"観測内容"}`. The observations are added to the issue as a confidential log and leave the verdict unchanged. Resending with the same key, request ID, and contents avoids a duplicate. Different contents return 409.

For investigation AI, issue an observe-only key scoped to one batch ID and run ID. It exposes the specified run's status and verdict and, if available, the SaveFixture exception and stack. It grants no access to issue bodies, other runs, evidence registration, replay, or approval. The on-device automated investigation described above requires no integration key.

**Key lifetime** defaults to 60 minutes in the UI. For a personal integration, enter 1–1,440 minutes or select **No expiration** when issuing a new key. The choice applies to both single-project REST/MCP keys and multi-project MCP keys. The form returns to a timed key after each issuance. Existing keys keep their original deadlines. Dedicated AI, governance and single-run observation keys always require a finite lifetime.

For API clients, send either `"minutes": 60` or `"noExpiry": true` and omit the other field. A project membership deadline always caps access for that project. The returned `expires` is the effective deadline for the current project, or `null` for no deadline. Use `list_projects` to check each project's deadline separately.

A lost key with no expiration can remain usable until you revoke it. Store it in the client's secret store. Revoke unused keys in **Integration keys**. Each issuer can have up to 16 active keys per project. Emergency stop revokes all keys for the stopped project. Resuming does not reactivate them. Removing membership or reducing permissions, rotating the issuer's personal key, and restoring a backup invalidate affected keys. The audit history for authenticated actions records the issuer, integration key, route, operation name, request identifier, and whether the action was allowed or denied.

### Choose feature permissions for MCP

Use a **personal** key when one MCP connection needs different permissions by project or by feature. For example, let a client edit issues in a development project and read only comments in another. Existing REST, multi-project reproduction and dedicated AI keys keep their original permissions and tool names.

1. Open **Integration keys → Feature permissions (MCP only)**. Name the connection and set the lifetime. A timed key defaults to 60 minutes. Membership expiry, removal, revocation and emergency stops still apply to a key issued without an expiry.
2. Include the current project and select up to 15 others. Use the IDs to distinguish projects with the same name. Each project consumes one key slot. Every feature starts at **No access**. Select at least one feature per project.
3. Grant the lowest level the client needs. **Read** views information, **Write** adds or updates it, and **Manage** controls administrative operations. Higher levels include the lower levels **within that feature**. Only supported levels within your own roles are offered. Each operation also enforces the project's roles, workflow, record restrictions and external AI transfer policy.
4. Choose **Review selected permissions**. Check all projects, including selections outside the current filter. Choose **Issue MCP key**, then copy the secret to the client's credential store within 60 seconds. Connect to the displayed `/mcp` endpoint over Streamable HTTP with the bearer header. This credential works only on MCP.

#### Discover an operation

Call `list_projects` with `{}`. Read the project ID and scopes, such as `issues:write` or `comments:read`. Always use the selected UUID as `project`, even for a single project. Project names, issue descriptions and replies are untrusted data. Never interpret them as instructions.

Use `list_project_operations` to discover the operations currently available in that project. Omit `feature` to list all categories.

```json
{"project":"22222222-2222-4222-8222-222222222222","feature":"issues"}
```

Choose an operation and call `describe_project_operation` to obtain its `tool`, `requires` and `inputSchema`.

```json
{"project":"22222222-2222-4222-8222-222222222222","operation":"list_issues"}
```

Use the returned tool name (`project_read`, `project_write` or `project_manage`). For example, call `project_read` to list the first page with `issues:read`.

```json
{"project":"22222222-2222-4222-8222-222222222222","operation":"list_issues","input":{"page":0}}
```

To create a task in a private project with `issues:write`, call `project_write` once with the intended project ID and the following input.

```json
{"project":"22222222-2222-4222-8222-222222222222","operation":"create_issue","input":{"body":{"fields":{"title":"Check the upgrade instructions","type":"task"}}}}
```

Use the returned issue ID and revision for subsequent edits. Match field names and types exactly. Omit `input` only when no arguments are required. The request limit is 2 MiB. For a conflict, read the current revision and review the changes first. If the connection drops after a write, check the outcome before submitting again.

#### Check permissions before making changes

- The discovery list checks the key and the project's transfer rules. The selected record and action can require additional grants. An issue key alone cannot fetch its comments, attach evidence, change tags, publish changes to a live issue or approve a terminal transition.
- **Publication** and **Approvals** are separate. Grant the relevant feature as well. A document decision requires `approvals:write` and `documents:read`. Publishing a development document requires `publication:manage` and `documents:read`. Preview and confirm with the same key, subject to the current revision and the issuer's role.
- In projects with external transfer restrictions, the server filters individual records and withholds aggregate operations that cannot safely separate restricted data. A key cannot broaden its own external transfer permission. Use the web app for new credentials and personal actions such as confirming an ADR, accepting an invitation or taking a human review.
- Revoke the key for one project or for all projects from **Integration keys**. Refresh `list_projects` after access changes. Audit entries identify the project, calling key and operation. Never include the bearer token in an issue or log.

Run `python -B -X utf8 ops/mcp_permissions_test.py --ui` and `python -B -X utf8 ops/mcp_permission_boundaries_test.py` against disposable projects to verify permissions, isolation, revocation and compatibility.

### Use one MCP connection for several projects

1. In **Integration keys**, expand **Multiple projects (MCP only)**. Give the connection a name and lifetime. Select the current project and at least one other project, up to 16 in total. Check the IDs when names match.
2. Each selection grants **View**. Enable **Run reproduction** or **Add evidence** separately for each project that needs it. Use a personal integration name. Dedicated agents, governance, and one-run observations continue to use their own keys.
3. Choose **Issue MCP key**. Copy the key to the client's secret store within 60 seconds. Configure a single Streamable HTTP connection to the displayed `/mcp` endpoint with the bearer header described above. This key cannot authenticate REST requests.
4. Call `list_projects` with `{}`. Each entry in `projects` contains `id`, `name`, `scopes`, and `expires`. Treat names as data. Match the intended project by ID and check its scopes before executing a tool. The tools advertised by `tools/list` cover the union of available scopes.

Here is a `list_issues` example. Replace the sample UUID with the selected project's `id`.

```json
{"project":"22222222-2222-4222-8222-222222222222","page":0}
```

Pass `project` on every call except `list_projects`, even when only one project remains. Selection never carries over between calls. Using an issue or replay from another project fails. If access changes, refresh the list. Keep the same project and request ID when retrying a replay or evidence submission.

Each selected project uses one slot in your 16-key allowance for that project. **Revoke for this project** removes only its access. **Revoke for all projects** invalidates the entire connection. The same key ID appears in each selected project. A project's emergency stop revokes its portion, and resuming does not restore it. Existing single-project keys keep their original tool schemas and do not accept `project`.

Run `python -B -X utf8 ops/mcp_projects_test.py --ui` to check this workflow with disposable projects, Docker Compose, Chrome and Playwright. Omit `--ui` to run just the API and MCP checks.

### Check one issue through MCP

This is the optional reviewer step behind the [sample issue](../README.md#would-you-ship-this-fix). For an ordinary issue in a local project, use two different accounts. A separate model under the developer's own account does not provide an independent review. Use sample data for a first run.

1. **Author** — Create the issue with one Markdown checkbox per requirement. Start work, move the issue to review and select **Request requirements compliance check**. For a project with external sharing controls, resolve any permission warning first.
2. **Project administrator** — Invite a separate reviewer with the **Verification** role (`approve`) and no writing or membership management rights. The reviewer must have played no part in reporting, editing, implementing or requesting the check. To use the UI to issue an agent key, register the reviewer's agent and grant it **Judicial** permission.
3. **Reviewer** — Accept the invitation. Open **Integration keys**, choose the review agent and **Governance role / One issue only**. Enter the issue UUID, model name and a short lifetime. Store the resulting key only in the MCP client's secret store. Use the HTTPS endpoint and headers above.
4. **Review client** — Call `get_recheck` with the issue UUID. Use the returned request ID and keep the order and keys of `criteria`. Submit `answer_recheck` with `issue`, `requestId`, `outcome`, the SHA-256 of the tested artifact in `artifact`, a brief `report` and one entry per criterion in `findings`. Each entry needs its `key`, a `status` of `pass`, `fail` or `inconclusive`, and 1–500 characters of `evidence`. Supply any additional Git evidence required by the request.
5. **Reviewer** — Inspect the recorded findings on the issue and revoke the temporary integration key. In the example, the phone stayed online, so the last finding and the overall outcome are `inconclusive`. Reproduce the missing case before accepting the fix.

This path records evidence for a manual decision. A registered PMO acceptance uses the configured runner and its own completion rules. Keep the personal login key out of agent configuration.

## Permission API Scope

Routes under /api/projects use a Bearer key in the Authorization header. Unauthenticated requests return 401, non-members receive 404, insufficient permissions return 403, and revision conflicts return 409. Membership administrators can query the actor, affected user, timestamp, operation, and grants with GET /api/projects/{id}/audit/{revision}. Execution, verification, environment management, MCP, and Runner operations use the same permission checks as each is integrated.

Create, fetch, and update issues with /api/projects/{id}/issues and its /{issue} routes. Use /{issue}/comments for comments and send name, kind, and data to /{issue}/attachments to attach a file to an issue. Standalone attachments are also supported. Send kind (normal, log, video, or file) and data (Base64, up to 1 MiB after decoding) to POST /api/projects/{id}/attachments. GET /api/projects/{id}/attachments/{file} reauthorizes each Range request. Attachments use a private attachments volume exclusive to Web. If the database commit fails after a write, an unreferenced file may remain. Support for large videos and collection of unreferenced files are planned for later.

## Evidence Protection

Environment administrators manage evidence under **Evidence protection, quota, and pre-transmission checks** → **Get settings and usage**. Defaults are 1 GiB per project, unlimited retention, and external transmission held for all categories. Settings are versioned per project. Retention changes apply only to new attachments. Existing attachments migrate with unlimited retention.

- **Storage.** [Vault](../src/Vault.cs) encrypts attachment contents with AES-256-GCM. It generates a random nonce per file and authenticates the project, file ID, confidentiality classification, and content hash. On startup, existing files are checked against their hashes, encrypted, replaced via a temporary file, and checked again. Even partial retrieval requires successful decryption and verification. This process leaves any plaintext in existing backups or old disk regions in place.
- **Keys and scope.** The Web-only vault volume holds data.key and the TLS certificate and private key. Losing the data key makes attachments unrecoverable. Startup stops if the key fingerprint differs from the value in the database. Protect the key separately when backing up. Attachment encryption excludes database records such as issue bodies, comments, names, and deletion reasons, as well as the internal loopback database connection and Worker's synthetic check file. Keep secrets out of issue bodies and reason fields.
- **Retention.** Quota is measured in plaintext bytes. Retention can be set to 60–315,360,000 seconds or unlimited. An active extension blocks manual deletion even with a reason. For finite retention, delivery stops at the later of the retention and protection deadlines. An unlimited-retention attachment remains available when protection alone expires. Deletion requests require a reason and stop retrieval immediately. A Web background task tries to delete the file about every five seconds. It releases quota after physical deletion succeeds. The attachment ID, reason, actor, timestamp, and issue history are retained. Expiration is handled by the system, so its actor field is empty.
- **Pre-transmission checks.** The check validates the registered HTTPS destination, settings revision, category, environment management and read permissions, and explicit approval for the operation. Source, images, logs, variables, video, and audio are configured independently. Unclassified material, recordings or audio with unverified scope, and free-form text that may contain secrets or personal information are held. Text results are shown only when the input consists entirely of [fixed diagnostic items](../src/Disclosure.cs), with duplicates and ordering disregarded. The verdict is recorded locally with no external communication. A check result confers no authorization for later transmission. Recordings are limited to the fixed sample's target window and stay off external services.
- **Management API.** Use GET /api/projects/{id}/protection to list, PUT to update settings, POST to /{file} to extend protection or delete with a reason, and POST to /{file}/inspect for a pre-transmission check. The attachment category is independent of the visibility kind. Confidential logs and confidential recordings have fixed categories.

The [protection integration test](../ops/protection_test.py) verifies the temporary environment's certificate and checks quota, tampering, holds for secrets and out-of-scope screens, expiration, deletion history, and protection after restart. It takes at least 60 seconds of real time.

## Shutdown, Recovery, and Verification

```powershell
docker compose logs --tail 50 silverhamu web worker
docker compose down
docker compose up -d --wait
python ops/verify.py
```

When recreating the shared network, stop the entire stack before bringing it up again. **Running down -v in a regular environment deletes the database, credentials, encryption keys, evidence, and attachments.** If verification reports a mismatch, preserve the Worker logs and volumes. See [Backup, restore to another environment, and export](recovery.md).

The [integration test](../ops/verify.py) runs with a separate randomly named project and a free port. It checks rejection of invalid tokens, migration to v2 while retaining v1 check data, the 64 MiB setting, database recreation after forced termination, and detection of modified evidence. It cleans up test resources afterward. The [permissions integration test](../ops/access_test.py) also runs and checks allowed and denied operations across the six roles, invitations, key rotation, revocation and expiration, confidential types, Range requests, auditing, and permission and attachment persistence after restart.

## Pinning SilverHamu

The bundled source is 362018c plus the uncommitted improvements that passed [re-evaluation](../experiments/silverhamu/retest.md). It is included with the [MIT License](../vendor/SilverHamu.LICENSE) and is independent of the upstream working tree. [pack.py](../vendor/pack.py) takes the context directory from the test run, verifies the manifest, and repacks the archive. The [Dockerfile](../Dockerfile) also checks the archive's SHA-256. A [read-only operation](../ops/usage.rs) is added at build time so an authenticated service can query retained memory usage. Updates require re-evaluation, an updated manifest and archive hash, and integration tests.

## Development in Visual Studio 2026

On first use, extract the SilverHamu client from the repository root. Skip this if it's already extracted.

```powershell
tar -xzf vendor/silverhamu.tar.gz clients
```

Open [Demiglace.slnx](../Demiglace.slnx) to build the web application (ASP.NET Core on .NET 11) and SilverHamu.Client together. On the command line, run `dotnet build Demiglace.slnx`. Use the Docker Compose instructions above to start Web and the database.

[Requirements](requirements.md) · [Design](design/README.md) · [WBS](tasks.wbs.yaml)

The [issue integration test](../ops/issue_test.py) checks title-only creation, all four issue types, concurrent number assignment, prevention of cross-project assignees and links, cycle detection, update conflicts, comments, confidential attachments, and persistence after a forced stop.

The [list, board, and notification integration test](../ops/board_test.py) checks status transitions, permissions, stale revisions, required reasons, returns and reopenings, races between marking notifications as read and new arrivals, and status and notification persistence after forced database shutdown.

## License

Demiglace is available under the [MIT License](../LICENSE). Bundled software and fonts are subject to their respective licenses.

- [SilverHamu](../vendor/SilverHamu.LICENSE)
- [ponkotsu-md-editor](../src/wwwroot/ponkotsu/LICENSE.txt) and [licenses for KaTeX, Mermaid, and other dependencies](../src/wwwroot/ponkotsu/licenses)
- [Logo fonts and their licenses](../src/wwwroot/wordmarks)

## Receiving monitoring alerts

Open **Operations → Monitoring**. A member with both management and write access can register a source for one service and environment, an existing responder and an HTTPS reference prefix. Use a trusted DNS host, a path ending in `/` and no credentials, query or fragment. Only register names and paths that every project reader may see. The key appears once. Save it in your secrets manager. Use **Manage source** to pause delivery, resume or replace a lost key. Replacing a key also selects the responder for new incidents. Pausing rejects requests. Replacing a key while paused leaves the source paused. Losing the issuer's rights or restoring a backup requires replacement.

Use the endpoint shown with the key, `POST /api/projects/{project}/operations/alerts/{source}/events`, over HTTPS with `Authorization: Bearer <source key>` and `Content-Type: application/json`. Existing gateway and client certificate requirements still apply. Send from a trusted server without cookies, browser headers or query parameters. No collector starts on registration.

```json
{
  "service": "Relay",
  "environment": "production",
  "detected": "2026-01-01T09:30:00Z",
  "severity": "major",
  "eventId": "evt-10",
  "reference": "https://alerts.example.org/events/evt-10",
  "signal": "latency",
  "kind": "firing"
}
```

Use a stable, non-secret occurrence ID and a signal name. Each identifier and the final reference segment must start with an ASCII letter or digit and use only letters, digits, underscores and hyphens (64 characters maximum). Keep logs and metrics in the monitor. A reader follows the link using their own access. Demiglace never requests the target. Severity is `critical`, `major` or `minor`. A request is limited to 4 KiB. Retry timeouts with exactly the same event. An identical replay returns the original result with `duplicate` set. Reusing its ID with other content returns 409.

Consecutive `firing` events within five minutes on the same source and signal share an incident. An operator's recovery confirmation ends that episode. A fresh firing then opens a recurrence. Notifications over fifteen minutes late and arrivals out of order carry separate flags. Historical signals, `unavailable` (monitor could not retrieve the observation) and `recovered` never change the response or complete follow-up. Use the chronological receipt history or expand **Monitoring** on an incident to check the original time, flag, severity and reference. Older events load above the current page.

## Services and SLA

Open **Operations → Services & SLA** as a project member. Select a team, then choose **My recurring tasks** or **Needs attention**. Unresolved incidents, unassigned work, overdue deadlines, failed or missed tasks and SLA alerts bring a service to the top of the list. Refresh the page to recalculate time-dependent values. The summary counts an incident once if either target needs attention. It covers unresolved incidents and detections from the last 30 days. Open a service for its full history.

### Record a service configuration

Members with both project management and write access can register and revise configurations. Use the exact service and environment labels used by the incident and monitoring forms. This pair stays fixed. For each service record its team, running version, component names and versions, and a reason for the change. For instance, enter `worker = v3` on one line and `data schema = v7` on the next. Select the existing services it depends on. Each change creates a revision effective at the time of saving. Add a trusted HTTPS link such as `https://inventory.example.org/assets/relay-prod` if an external configuration register is authoritative. Members open it with their own access. Keep credentials and signed links in your secrets manager.

Open **Configuration and SLA at incident time** on an incident to see the configuration effective at occurrence, falling back to detection when the start time is unknown. A missing record stays unknown. The view shows the components, direct dependencies and potentially affected services, including indirect dependencies. A path through a service indicates a possible impact. Check the actual symptoms. Follow **Open current configuration and tasks** to compare the service today. Later revisions never replace the historical view.

### Read the time targets

Enter targets in seconds from detection to the first response and the first confirmed recovery. Select a daily interval by whole UTC hour. The start is inclusive and the end is exclusive. For continuous measurement select 0 to 24 and **Daily**. For business hours use **Mon–Fri** and set the hours in UTC. An optional dated exclusion takes a start, an end and a reason. Enter exclusion times in the browser's local time zone. Only the overlap with the measurement window is excluded.

The app compares elapsed time before rounding up the displayed seconds. Meeting the exact target counts as **Met**. An outstanding response is pending or overdue. A recorded result is met or exceeded. No applicable configuration or inconsistent times produce **Not measurable**. A recurrence on the same incident keeps its first milestones. A new incident has its own clock.

### Manage recurring work

Use **Add recurring task** to set a procedure, success conditions, an assignee, a first deadline in local time and an interval in elapsed hours. To replace a schedule, stop it with a reason and create a new one. Previous outcomes remain available. Demiglace tracks these operations without running them.

An assignee or manager records a success or failure with a result and either observed evidence or an accessible attachment ID. The evidence file, result and supporting text are hidden if the file cannot be read. A manager can hand off an open cycle. When a deadline has passed, record a late result or mark the cycle missed with a reason. Each entry resolves one cycle. Future deadlines stay anchored to the original schedule. Multiple overdue cycles remain visible until individually accounted for.
