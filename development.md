# Develop pravah-pipeline

## Change

Edit the library, the job scripts, or the shared workflows in this repository. Leave product files and generated product workflows in `pravah-products`.

## Test locally

Use Python 3.12 or later. From this repository, install the dependency and run the tests.

```powershell
python -m pip install pyyaml
python -m unittest discover -s tests -v
```

The tests use this checkout. Keep `pravah-demo-service` beside this repository if you want the live health-check test to run.

## Deploy

Commit the change and push `main`. A product does not use the new commit until you update that product. In `pravah-products`, follow `getting_started.md` to pin the commit, regenerate the workflow, and start a release.
