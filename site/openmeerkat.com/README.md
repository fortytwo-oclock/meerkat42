# openmeerkat.com homepage

Static marketing site served from Cloudflare (Pages-style: `index.html`, `/styles.css`, `/app.js`, `/assets/*`).
These files were snapshotted from the live site on 2026-11-30 because the source was not in this repo.
Only the root page files are here; `/assets/*`, `/privacy`, `/terms`, `/support` and `/testflight/` still live only in the deployed project.

`_headers` holds the response headers in Cloudflare Pages format. If the headers are set some other way
(a Transform Rule or a Worker), copy the `Content-Security-Policy` line from it into that place instead.
