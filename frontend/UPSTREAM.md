# Upstream

Imported as plain files from
https://github.com/realworld-apps/angular-realworld-example-app at commit
`a7a19c511b0b25aab1d929a4c0fe6ba55aaeff5c` (MIT, see `LICENSE`).

`realworld/` holds the theme stylesheet and SVGs that upstream takes from its
git submodule, https://github.com/realworld-apps/realworld at
`4248dbe042138a357578c15a655a38c12abba353` (MIT, see `realworld/LICENSE.md`).

Changes made here:

- API base URL is same-origin `/api` (`api.interceptor.ts`).
- `bun.lock` replaced by `package-lock.json`; the image builds with node and npm.
- Production build does not inline fonts or critical CSS, so the Content Security
  Policy can forbid inline scripts. Font links use `https://`.
- Left out: `.github/`, `.husky/`, `.gitmodules`, `CLAUDE.md`.
- Added: `Dockerfile`, `nginx/`, `compose/`, and `/version.json` in the image.
