# Demiglace

**A self-hosted issue tracker for solo developers and small teams working with coding agents.** Write down what a fix must do, let a separate reviewer check each requirement, and see the evidence before you close the issue.

[Explore the live project](https://demiglace.dhq-boiler.dev/public/dogfooding) · [Open the board](https://demiglace.dhq-boiler.dev/public/dogfooding#/board) · [Try it locally](#try-it-locally) · [Operations guide](docs/operations.md)

## Would you ship this fix?

A notes app saves two copies when a phone retries a request. The coding agent says it fixed the bug. A separate reviewer checks three cases.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/requirements-check-dark.png">
  <img src="docs/images/requirements-check-light.png" width="762" alt="Two checks passed. Retrying saved one copy and two distinct notes survived. Offline sync is unchecked because the test phone stayed online.">
</picture>

**The next step is to test a reconnect.** The reviewer can attach findings through the built-in [Model Context Protocol (MCP) endpoint](docs/operations.md#check-one-issue-through-mcp). Recording the result leaves issue #8 in review. You can send it back with the missing test or accept it once you have the evidence.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/issue-board-dark.png">
  <img src="docs/images/issue-board-light.png" alt="Kanban board for a sample notes app. Issue #8, Retrying Save creates a duplicate note, is in review. Cards show the responsible person or the agent and its owner.">
</picture>

Both screenshots come from a local project with sample issues and a scripted MCP reviewer. You can start with manual reviews and connect agents later.

**[Run this review locally](docs/local-demo.md)** · [日本語の手順](docs/local-demo.md#日本語)

From this checkout, run `python ops/demo.py start` with Python 3.10+, local Docker with Linux containers and Compose 2.24.4+. One sample issue starts at 2/3. Send it back, rerun the checks, then decide whether to accept. The script uses its own volumes and a temporary localhost port. No AI account is needed.

## Explore without installing

Demiglace tracks its own development. Follow [a real issue from start to finish](https://demiglace.dhq-boiler.dev/public/dogfooding#/issues/187/timeline) or read the [project requirements](https://demiglace.dhq-boiler.dev/public/dogfooding#/documents/requirements). Browsing is free and needs no account. Choose **EN** for English. The live project accepts real reports from passkey users. Use a local project for experiments.

## Try it locally

Use Git, Docker with Linux containers, Docker Compose and PowerShell. The first build downloads dependencies. This walkthrough runs on one machine without an AI account, a cloud subscription or a Windows test runner. If port 5188 is busy, set `$env:DEMIGLACE_PORT=5189` before startup and use 5189 in both URLs below.

```powershell
git clone https://github.com/dhq-boiler/Demiglace.git
cd Demiglace
docker compose up -d --build --wait
docker compose exec -T web cat /vault/server.pem | Set-Content -Encoding ascii demiglace-local.pem
curl.exe --cacert demiglace-local.pem https://127.0.0.1:5188/api/status
docker compose exec -T web dotnet Demiglace.dll user create-admin alex
```

1. Save the **personal key** from the last command privately. Create the administrator only once. Open [your local instance](https://127.0.0.1:5188/) and verify its [local HTTPS certificate](docs/operations.md#local-https) against `demiglace-local.pem` before entering the key.
2. Choose **EN** if the page is in Japanese. Sign in, enter `Notes` under **New project name**, then choose **Create**.
3. In **Issues**, choose **+ New issue**. Enter `Retrying Save creates a duplicate note` as the title. Paste the following into **Details** and choose **Save**.

```markdown
- [ ] Save one copy when the client retries a request.
- [ ] Keep both notes when their content is identical.
- [ ] Sync offline changes when the phone reconnects.
```

Return to **Issues** and choose **Kanban** to find your issue under **Open**. The screenshots show a later review in a populated example. Your new project starts empty.

Run `docker compose stop` to pause the stack and `docker compose up -d --wait` to resume. Keep this setup private. See [backup and recovery](docs/operations.md#shutdown-recovery-and-verification) before removing volumes.

## Add features as you need them

- **Working solo?** Track bugs on the [board](docs/operations.md#issue-list-kanban-board-and-notifications) or [connect an MCP client](docs/operations.md#rest-and-mcp-integrations).
- **Want an independent check?** [Invite a reviewer](docs/operations.md#first-login-and-invitations). The author and reviewer need separate accounts. [Check the sample issue](docs/operations.md#check-one-issue-through-mcp) with a key limited to that issue.
- **Sharing a project?** [Link pull requests](docs/operations.md#managing-pull-requests-from-issues) and [distinguish AI reviews from human reviews](docs/operations.md#separate-ai-and-human-reviews).
- **Need a record of decisions?** [Inspect the audit trail](docs/operations.md#system-audit) and [manage evidence](docs/operations.md#evidence-protection).

## Why we build Demiglace

We build Demiglace to support the people who make software for others. When a bug returns, the next developer can see what the team tried, why it chose a fix, and how it checked the result. That leaves more time to listen to users and improve the software they rely on.

The people who maintain Demiglace deserve that time, too. Before adding a feature, we ask who saves time and who takes on more work. If keeping it running would overburden one person, we change its scope or priority.

We credit contributors for code, testing, documentation, and maintenance in the way they prefer. We'd love to hear what Demiglace helped you do. Feedback, thanks, and patches are always optional.

[Design notes](docs/design/README.md) and [evaluation limits](docs/release-decision.md) are available in Japanese.

[MIT License](LICENSE) · [Third-party licenses](docs/operations.md#license)
