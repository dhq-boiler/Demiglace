# Read-only dogfooding index

[Open the live Demiglace project](https://demiglace.dhq-boiler.dev/public/dogfooding)

This page shows every current and future issue title and its current status in one project, newest issue first. Searches and status filters run in the browser. The page checks for changes every minute while visible and when you return to the tab. A failed refresh keeps the previous list visible and signals that the data may be stale.

Anyone with the URL can read the list. Do not put secrets, personal information or private customer names in titles or status labels. Review existing titles and labels before enabling the page. Publishing a title can expose it to copies outside your control.

The page does not include descriptions, comments, attachments, issue IDs, member details or links into the authenticated workspace. It grants no project permissions. The project owner's separate snapshot publishing feature continues to use its original preview, approval, expiration and stop controls. Stopping a snapshot does not disable the live index.

## Enable on a self-hosted instance

1. Keep the Web service private. Set `DG_PUBLIC_DOGFOODING_PROJECT` on **Web only** to the selected project's UUID in hyphenated form. Recreate Web. Missing, zero or malformed IDs leave the route disabled. A missing project returns 404.
2. Check `GET /public/dogfooding` through the private endpoint and compare every title and status with the source project. Check the notice beside the title field when editing an issue.
3. Expose only the literal HTTPS path `/public/dogfooding` for GET and HEAD. The page is self-contained. No assets, API endpoints or login pages need anonymous access. Reject query strings and alternate paths. Strip incoming credentials, cookies, forwarding headers and request bodies on this route. Keep upstream TLS verification enabled.
4. Where client certificates protect the workspace, enforce successful verification for **every other request**, including static files and application APIs. Test the proxy configuration and the anonymous and authenticated paths independently before linking to the page.

To stop publication, close the proxy exception first. Remove the environment variable and recreate Web. Confirm the page is unavailable both outside the proxy and on the private endpoint.

## Language and appearance

The public page uses Japanese for a Japanese browser and English otherwise. The workspace starts in Japanese. The globe switches between Japanese and English. The sun and moon switch between light and dark themes. The initial theme follows the system. Explicit choices are saved in this browser for the same origin. Switching languages in the workspace reloads the page, so save edits first. The public page keeps its current search and filter.

The language setting changes interface text, including built-in status labels. It does not translate user content or send text to a translation service. Custom workflow labels, recorded history and document templates retain their source language.

## Verification

With Docker Compose, Python, Node.js, Chrome and the project's Playwright dependency available, run `python -B -X utf8 ops/dogfooding_test.py`. This uses disposable projects. It does not publish a project or alter production settings.
