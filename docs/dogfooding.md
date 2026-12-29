# Public project workspace

[Explore Demiglace dogfooding](https://demiglace.dhq-boiler.dev/public/dogfooding)

**Release note.** The link above still points to the live service. Until the service is upgraded, the earlier index shows every issue title and status. After the upgrade, only PO-approved content appears at this address.

Visitors can open a dashboard, list, board, workflow diagram, issue or timeline without signing in. The public page never sends project credentials to refresh its data. It checks the same page every minute while visible and when the tab becomes visible. On failure it clears the old data. Stopping access cannot recall copies someone already saved.

Choose a status on the workflow diagram to open the matching issues. Search by title, description or `#` followed by the public number. The member view provides **Copy public link**. Public numbers are stable and independent of internal issue numbers. A link ending in `#/issues/28/timeline` opens the timeline for public issue 28, in chronological order.

## Choose what to share

1. A current product owner with project read access opens **Issues → Public access**. The first review starts with nothing selected. Choose individual summaries or select summaries for the current search results. A summary includes the title, issue type and status. If an issue has a parent, include the parent or omit the child. To hide a parent, clear its children in the same review.
2. Use **Choose details** to inspect the current description, previous status changes and individual comments. Select only material suitable for anyone to copy. Review the project name and workflow too. The public page omits workflow labels and connections until there is at least one listed issue.
3. Designate members who can post publicly. Review external AI permissions separately. Neither project write access nor a public issue grants permission to send that issue to an agent.
4. Open **Preview public content**. Review the exact visitor view, public authors and AI permissions. Acknowledge the review and approve within 15 minutes. If the underlying issues, comment counts, membership, workflow or settings have changed, refresh and review again.

The public view uses plain text. It excludes attachments, embedded images, private notes, earlier descriptions, edit diffs, status reasons, member identities, internal IDs and audit records. The app checks for common secret patterns in posts. Public text also rejects recognizable URLs, image references, email addresses and UUIDs. Automated checks cannot identify all sensitive information. Review the actual wording, including names in free text.

### Posting after approval

| Audience | What happens |
| --- | --- |
| Project only | Default for new issues and comments, including older clients. Internal notes on a public issue stay inside the project. |
| Public | Designated writers choose this before typing. Published descriptions can be updated directly. New public issues, explicit public comments and future status changes on listed issues appear without another PO review. |
| Restricted group | Use **Restricted groups** for a separate issue or **Restricted comments** on an existing issue. Only active members who belonged to this group when the post was made can see it. Replies also respect the original audience. |

Changing a summary-only issue to include its description, or sharing an existing internal comment, requires another PO review. An editor that omits the audience cannot overwrite public text. Use an internal note for private follow-up. Group posts are text-only and have their own storage, access checks and history. They never enter normal issue lists, notifications, exports, AI tasks or the public preview. They do not run the regular issue workflow. A PO cannot add themselves to a group. Leaving, losing project read access or disabling an account ends that membership period. Rejoining does not restore older posts.

### External AI

The PO can allow processing an issue even if its publication checkbox is clear. The grant covers the approved type, title, description, expected result, actual result and reproduction steps. Existing client scopes, agent assignments and task-specific checks still apply. Changing those fields revokes the grant. Public comments and restricted discussions are outside the grant. Mixed-source trace, improvement and replay reads through integration keys are disabled for this project.

In this release the grants are stored in the approved workspace configuration. Stopping the workspace or invalidating the owner's term or the workflow revision disables these grants too. Plan the upgrade around any pending automated work. An agent that has already received data cannot be made to forget it.

## Stop or change publication

The PO or a project manager with read access can stop publication in **Public access**. New anonymous requests then return 404. The next review starts with empty selections. Removing and reinstating the approving PO or revising the workflow requires fresh approval. Changing the project name leaves the approved public name in place until the next review.

## Hosting and upgrades

- Set `DG_PUBLIC_DOGFOODING_PROJECT` on Web only to one project UUID in hyphenated form. Missing, zero or invalid IDs disable the route. Other projects retain their separate snapshot controls. The designated project uses this workspace instead of snapshot publication.
- **Upgrading from the automatic title index closes that index immediately.** The public path returns 404 until the first PO approval. Past exposure of a title gives no consent to publish other fields. Keep the proxy closed if rolling back to an older build that exposes all titles.
- Allow only GET and HEAD on the exact HTTPS path `/public/dogfooding`. Reject query strings and alternate paths. Strip credentials, cookies, forwarding headers and request bodies there. Keep upstream TLS verification enabled. Preserve the certificate and authentication checks on every other path, including assets and APIs. Test both sides of the proxy before sharing the URL.
- The page embeds its own assets. The serialized public data is limited to 4,000,000 characters. Reduce the selection if it exceeds the limit. The publication and the ordinary issue update commit together.
- The globe changes the interface language between Japanese and English. The sun and moon change the theme. No issue content is sent for translation by the page. Explicit preferences apply to this browser and origin.

## Verify with synthetic projects

Run `python -B -X utf8 ops/dogfooding_test.py` with Docker Compose, Node.js, Chrome and the project's Playwright dependency. Run `node ops/guest_workspace_ux.cjs` with the project UI dependencies on `NODE_PATH` and the .NET 11 SDK to exercise responsive layouts, keyboard access, stop and recovery. Both suites use synthetic content. Add `--sample` to the Node command to generate and check `artifacts/144-guest-sample.html`, an offline example with four fictional issues.
