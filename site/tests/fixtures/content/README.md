# Content fixtures

Small content trees for `site/tests/content.test.js` and `site/e2e/docs.spec.js`, so the
tests do not depend on the real pages under `site/content`. They follow
`site/content/CONTRACT.md`. `valid/` builds; each other folder breaks one rule and must
fail the build. Nothing here is published.
