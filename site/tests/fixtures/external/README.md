# External doc source fixtures

For `site/tests/external-docs.test.js`. `repo/` stands in for the repository root: the build
reads `repo/docs/next/*.md` as the external doc sources (see "External doc sources" in
`site/content/CONTRACT.md`). `content/` is a small content folder whose page links to them.
`missing/` lacks one source and must fail the build. Nothing here is published.
