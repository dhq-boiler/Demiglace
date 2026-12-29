# Public project workspace

Open [Public projects](https://demiglace.dhq-boiler.dev/) and select a project to visit its dashboard. A browser with a valid member certificate keeps the sign-in form and shows the same project cards below it. If the browser asks for a client certificate, visitors can dismiss the prompt without selecting one.

The [direct link to Demiglace dogfooding](https://demiglace.dhq-boiler.dev/public/dogfooding) works after the PO approves publication. The directory shows only the approved project name, public path and public issue count. Private projects and one-off sharing links never appear. A failed refresh clears the cards and offers a retry.

The project is **Private** until its product owner (PO) approves the public preview. While it is Private, its direct link returns 404.

Visitors can open a dashboard, list, board, workflow diagram, issue or timeline without signing in. The public page never sends project credentials to refresh its data. It checks the same page every minute while visible and when the tab becomes visible. On failure it clears the old data. Stopping access cannot recall copies someone already saved.

Issue descriptions and timeline comments support Markdown headings, lists, read-only task checkboxes, tables, quotes and code. The public page and the PO preview use the same local Markdown parser. Raw HTML is shown as text. Markdown links and images show their labels without opening or fetching the target.

Choose a status on the workflow diagram to open the matching issues. Search by title, description or `#` followed by the public number. The member view provides **Copy public link**. Public numbers are stable and independent of internal issue numbers. A link ending in `#/issues/28/timeline` opens the timeline for public issue 28, in chronological order.

## Open a public issue

Select **New public issue** on the public workspace and register a passkey for free. The browser stores a discoverable passkey. Demiglace verifies it and assigns a project-specific pseudonym. Sign in with the same passkey after signing out or restarting Web. There is no email recovery. This account can only create public issues. It has no member access, editing, uploads, comments or AI permissions.

Review the title, description and destination before publishing. Do not include confidential details. Posts become public immediately and receive a stable public number. A retry with the same request ID and content returns the existing number. The service allows five submissions per poster in ten minutes, rejects repeated content for ten minutes, and allows thirty submissions per project in five minutes.

## Moderate external submissions

A project manager can open **Moderation** to grant or revoke ban permission for an active reader or registered AI agent. Each action needs a reason. Select an external issue to ban its author in this project until the chosen time or indefinitely. The server checks the ban on every new submission, including existing sessions. A manager can hide a single external issue while retaining its internal record. A published child must be handled separately first. Unbanning never republishes hidden material. A ban applies to one account. A new registration can belong to the same person.

An authorized agent owner can request a short-lived key at the existing member endpoint `POST /api/projects/{id}/clients` with matching `name` and `agentName`, `scopes: ["moderate"]` and `minutes`. The only MCP tools available are `get_moderation`, `ban_poster` and `unban_poster`. The equivalent integration POST endpoints are `/api/integration/moderation/status`, `/ban` and `/unban` under that prefix. Use the returned revision and internal issue number with a reason. Optionally supply an ISO 8601 expiry in `until` for a ban. This scope returns pseudonyms and ban status without issue text or member identities. Revoking and regranting permission requires a fresh key.

Public issue timelines show new safe tag additions and removals while the issue is public. The PO can include older changes with issue history. The timeline groups additions and removals separately and shows a color chip for each label. Earlier issues sometimes stored only tag IDs. For those events the workspace matches IDs to this project's catalog, marks the source, and keeps that reference stable through later renames or deletions. Recorded names take precedence. An unresolved label stays out of public history. Recovering labels does not republish the existing public history.

## Choose project visibility

1. As the current PO with read access, select the **Private** badge next to the project name, then **Public**. The project remains Private during review.
2. The first review includes all eligible issues, current descriptions, status changes and comments. Check **Restrict to project** for exceptions. Hiding an issue hides all its descendants. Use **Choose details** to omit a description, previous status changes or individual comments. Internal notes, restricted discussions and attachments stay out. Older records without an audience can appear in the first preview. Check their wording carefully.
3. Check **Public posting permissions**. The first review proposes current writers. Remove anyone who should post only internally. External AI permission is separate and initially off for every issue.
4. Open **Preview public content**. Review the exact visitor view, public authors and AI permissions. Acknowledge the review and approve within 15 minutes. If the underlying issues, comment counts, membership, workflow or settings have changed, refresh and review again.

The public view renders a safe subset of Markdown. It excludes attachments, embedded images, private notes, earlier descriptions, edit diffs, status reasons, member identities, internal IDs and audit records. The app checks for common secret patterns in posts. Public text also rejects recognizable URLs, image references, email addresses and UUIDs. Automated checks cannot identify all sensitive information. Review the actual wording, including names in free text.

### Posting after approval

| Audience | What happens |
| --- | --- |
| Project only | Select this to hide a new issue or add an internal note. It is the default for clients that omit the audience, comments on hidden issues and users without public posting permission. |
| Public | The default for new issues and comments on public issues by approved writers in a Public project. Check the destination before posting. Published descriptions, comments and status updates appear immediately. |
| Restricted group | Use **Restricted groups** for a separate issue or **Restricted comments** on an existing issue. Only active members who belonged to this group when the post was made can see it. Replies also respect the original audience. |

A new issue in a Private project can inherit the project setting or be restricted to the project. Only inherited issues are proposed for publication. Internal notes cannot be promoted to public comments. An editor that omits the audience cannot overwrite public text. Group posts are text-only and have their own storage, access checks and history. They never enter normal issue lists, notifications, exports, AI tasks or the public preview. A PO cannot add themselves to a group. Leaving, losing project read access or disabling an account ends that membership period. Rejoining does not restore older posts.

### External AI

The PO can allow processing an issue even if its publication checkbox is clear. The grant covers the approved type, title, description, expected result, actual result and reproduction steps. Existing client scopes, agent assignments and task-specific checks still apply. Changing those fields revokes the grant. Public comments and restricted discussions are outside the grant. Mixed-source trace, improvement and replay reads through integration keys are disabled for this project.

In this release the grants are stored in the approved workspace configuration. Stopping the workspace or invalidating the owner's term or the workflow revision disables these grants too. Plan the upgrade around any pending automated work. An agent that has already received data cannot be made to forget it.

## Stop or change publication

To hide an issue immediately, open it as PO, select **Restrict to project** and confirm. This hides its descendants too and revokes their AI permissions. To review an exception, open **Public** next to the project name and select **Public** again. Lowering a restriction requires another preview and approval.

To close the project, the PO or a project manager with read access selects **Public → Private → Make private**. New anonymous requests return 404. Issue exclusions persist. Reopening, reinstating the approving PO or revising the workflow requires fresh approval. Renaming the project leaves the approved public name in place until the next review.

## Hosting and upgrades

- Set `DG_PUBLIC_DOGFOODING_PROJECT` on Web to the UUID of the dogfooding project in hyphenated form. An absent, zero or invalid UUID disables that route.
- To make additional workspaces eligible, set `DG_PUBLIC_WORKSPACES` on Web to semicolon-separated `slug=project-uuid` pairs. The limit is 16 workspaces including dogfooding. Use unique lowercase slugs of 1–40 ASCII letters, digits or hyphens, starting with a letter. UUIDs and `dogfooding` are reserved. Add a matching exact proxy rule for each route. Never recycle a public path. A different path requires fresh approval.
- Configuration alone does not publish anything. Each configured project uses workspace publication and its separate external AI consent rules. Check pending automation before switching. Projects outside this list retain their separate snapshot controls. Make a workspace Private before removing its configuration.
- **Upgrading from the automatic title index closes that index immediately.** The public path returns 404 until the first PO approval. Past exposure of a title gives no consent to publish other fields. Keep the proxy closed if rolling back to an older build that exposes all titles.
- At the HTTPS proxy, add [the directory location](../ops/public-directory.nginx.conf) and allow exactly `~^NONE:/$ 0;` alongside the existing dogfooding rule in the map keyed by `$ssl_client_verify:$request_uri`. Adjust the upstream and host for your installation. A valid client certificate keeps the member entry point. Anonymous GET and HEAD on `/` reach the self-contained directory. The same URL with `Accept: application/json` returns the cards. The upstream path `/public-projects` stays behind the client-certificate gate.
- For each workspace allow only GET and HEAD on the exact approved HTTPS path, such as `/public/dogfooding`. Reject query strings and alternate paths. Strip credentials, cookies, forwarding headers and request bodies. Keep upstream TLS verification enabled. Preserve the certificate and authentication checks on all other paths including assets and APIs. When rolling back, close the anonymous root before reverting the Web image.
- The page embeds its own assets. The serialized public data is limited to 4,000,000 characters. Reduce the selection if it exceeds the limit. The publication and the ordinary issue update commit together.
- The globe changes the interface language between Japanese and English. The sun and moon change the theme. No issue content is sent for translation by the page. Explicit preferences apply to this browser and origin.

## Add the PM role to an existing PO

A project manager with member management permission can add the PM role to an active PO who has read access. Leave the account, display name, expiration, sensitive file permissions and all other roles unchanged. This keeps the PO's existing publication, posting permissions and agent grants in place. Existing integration keys for that member are still revoked. A participant holding both roles must review each document proposal separately as PM and PO. Adding PM does not cast either vote.

## Share a reviewed document revision

Open **Document visibility** from the issue list as a project manager with read access. The project must be configured as a public workspace and made Public by the PO. All four document types start private. Each type has its own setting.

1. Select a project charter, requirements, basic design or detailed design revision. The charter preview includes only the principles. The other previews include approved chapter text, with Git changes available after integration. Drafts, repository details, attachments and approval records stay out of the public view.
2. Review the exact public rendering, confirm the checkbox and publish within 15 minutes. Screening can reject contact information, internal links, secrets or images. Review the entire text for other sensitive details. A change to the source, membership or publication settings can require a fresh preview.
3. Readers can expand **Documents** in the sidebar to find the public revisions. The group is hidden until at least one document is public. A direct link expands the group and highlights the document. Append a fragment such as `#/documents/requirements` to the workspace URL. The current public revision remains pinned across edits. Repeat the preview to replace it, or withdraw that document separately. Switching to Private stops publication and clears the selections. Making the project Public again requires a fresh review for each document.

Run `python -B -X utf8 ops/guest_documents_test.py` with Docker, Chrome and Playwright to check permissions, source revisions, withdrawal, restart and private-to-public transitions using synthetic data.

## Enable external submissions

Set `DG_PUBLIC_POSTING_ORIGIN` on Web to the exact canonical HTTPS origin without a trailing slash. Leave it unset to keep browsing read-only. In [the posting proxy example](../ops/public-posting.nginx.conf), add the first commented rule to the existing client certificate map, the second to the HTTP context and the location to the HTTPS server. Adapt the slug and upstream to the deployment. Keep the default certificate requirement for every other route. To stop new submissions immediately, close the public action route at the proxy.

## Verify with synthetic projects

Run `python -B -X utf8 ops/public_posting_test.py` for two isolated projects, a disposable HTTPS proxy and a Chrome virtual authenticator. Run `python -B -X utf8 ops/tag_timeline_test.py` to exercise tag events and public history.

Run `python -B -X utf8 ops/public_directory_test.py` with OpenSSL and the Nginx stable-alpine image to verify the certificate boundary, directory transitions and guest navigation in a disposable environment. Run `python -B -X utf8 ops/dogfooding_test.py` with Docker Compose, Node.js, Chrome and the project's Playwright dependency. Run `node ops/guest_workspace_ux.cjs` with the project UI dependencies on `NODE_PATH` and the .NET 11 SDK to exercise responsive layouts, keyboard access, stop and recovery. Both suites use synthetic content. Add `--sample` to the Node command to generate and check `artifacts/144-guest-sample.html`, an offline example with four fictional issues.
