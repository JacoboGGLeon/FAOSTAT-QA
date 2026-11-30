# First release: 0.1.0a1

The repository is FAOSTAT-QA. The Python distribution is `faostat-qa` and module
name is `faostat_qa`. The independent upstream generator is `fao2hkb`.

1. Review and merge the bootstrap PR after CI passes.
2. Configure a PyPI pending Trusted Publisher in the owner's account:
   project `faostat-qa`, owner `JacoboGGLeon`, repository `FAOSTAT-QA`,
   workflow `publish.yml`, environment `pypi`.
3. Configure the GitHub `pypi` environment and its reviewer rules.
4. Create tag `v0.1.0a1` on the reviewed commit and publish a GitHub prerelease.
5. The workflow tests, validates the tag against package metadata, builds wheel
   and sdist and publishes through OIDC.
6. Verify `pip install --pre faostat-qa==0.1.0a1` in a fresh environment.

No PyPI credentials are stored in the project. No upload is part of local tests.
Publishing the GitHub release will trigger a public PyPI upload after setup.

Trusted Publishing documentation:
https://docs.pypi.org/trusted-publishers/creating-a-project-through-oidc/
