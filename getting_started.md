# Getting started with pravah-pipeline

This repository is the library for a product release. It holds the workflow generator, the freeze, build, assemble, and stage job code, and the shared GitHub workflows.

A product in `pravah-products` pins one commit of this repository in `pipeline_revision`. Changing this repository does not change a product until that product updates its pin and regenerates its workflow.

Read [development.md](development.md) to change, test, and publish this library. Read [architecture.md](architecture.md) for the release model. Read [low-level-design.md](low-level-design.md) for the job and record design.
