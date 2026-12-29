# Public project workspace

[Explore Demiglace dogfooding](https://demiglace.dhq-boiler.dev/public/dogfooding)

The project is **Private** until its product owner (PO) approves the public preview. While it is Private, the link returns 404.

Visitors can open a dashboard, list, board, workflow diagram, issue or timeline without signing in. The public page never sends project credentials to refresh its data. It checks the same page every minute while visible and when the tab becomes visible. On failure it clears the old data. Stopping access cannot recall copies someone already saved.

Choose a status on the workflow diagram to open the matching issues. Search by title, description or `#` followed by the public number. The member view provides **Copy public link**. Public numbers are stable and independent of internal issue numbers. A link ending in `#/issues/28/timeline` opens the timeline for public issue 28, in chronological order.

## Choose project visibility

1. As the current PO with read access, select the **Private** badge next to the project name, then **Public**. The project remains Private during review.
2. The first review includes all eligible issues, current descriptions, status changes and comments. Check **Restrict to project** for exceptions. Hiding an issue hides all its descendants. Use **Choose details** to omit a description, previous status changes or individual comments. Internal notes, restricted discussions and attachments stay out. Older records without an audience can appear in the first preview. Check their wording carefully.
3. Check **Public posting permissions**. The first review proposes current writers. Remove anyone who should post only internally. External AI permission is separate and initially off for every issue.
4. Open **Preview public content**. Review the exact visitor view, public authors and AI permissions. Acknowledge the review and approve within 15 minutes. If the underlying issues, comment counts, membership, workflow or settings have changed, refresh and review again.

The public view uses plain text. It excludes attachments, embedded images, private notes, earlier descriptions, edit diffs, status reasons, member identities, internal IDs and audit records. The app checks for common secret patterns in posts. Public text also rejects recognizable URLs, image references, email addresses and UUIDs. Automated checks cannot identify all sensitive information. Review the actual wording, including names in free text.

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

- Set `DG_PUBLIC_DOGFOODING_PROJECT` on Web only to one project UUID in hyphenated form. Missing, zero or invalid IDs disable the route. Other projects retain their separate snapshot controls. The designated project uses this workspace instead of snapshot publication.
- **Upgrading from the automatic title index closes that index immediately.** The public path returns 404 until the first PO approval. Past exposure of a title gives no consent to publish other fields. Keep the proxy closed if rolling back to an older build that exposes all titles.
- Allow only GET and HEAD on the exact HTTPS path `/public/dogfooding`. Reject query strings and alternate paths. Strip credentials, cookies, forwarding headers and request bodies there. Keep upstream TLS verification enabled. Preserve the certificate and authentication checks on every other path, including assets and APIs. Test both sides of the proxy before sharing the URL.
- The page embeds its own assets. The serialized public data is limited to 4,000,000 characters. Reduce the selection if it exceeds the limit. The publication and the ordinary issue update commit together.
- The globe changes the interface language between Japanese and English. The sun and moon change the theme. No issue content is sent for translation by the page. Explicit preferences apply to this browser and origin.

## Verify with synthetic projects

Run `python -B -X utf8 ops/dogfooding_test.py` with Docker Compose, Node.js, Chrome and the project's Playwright dependency. Run `node ops/guest_workspace_ux.cjs` with the project UI dependencies on `NODE_PATH` and the .NET 11 SDK to exercise responsive layouts, keyboard access, stop and recovery. Both suites use synthetic content. Add `--sample` to the Node command to generate and check `artifacts/144-guest-sample.html`, an offline example with four fictional issues.
