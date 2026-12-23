# Pravah low-level design

## Introduction

Pravah is a release platform. It builds one product from its repositories, deploys that release through the product's stages, and records the release each stage runs. GitHub Actions runs the jobs. GHCR stores the private images. A company computer runs the builds and deployments.

`pravah-pipeline` is the library for the workflow that orchestrates a product's release steps. The release jobs call its step implementations and stage rules. `pravah-products` holds the product configuration, the generated workflows, and the stage records. An application keeps its own code. It does not import Pravah to serve users.

The product file is the framework boundary. A team names the repositories, stages, and step implementations. Pravah owns the order, the checks, and the stage record. The running application stays outside that sequence.

## Overview

Pravah builds a product once and deploys that same release through every stage. A product can include `frontend`, `backend`, `library1`, and `library2`. `frontend` and `backend` are running programs. `library1` and `library2` are built into those programs. The [run graph](https://docs.github.com/en/actions/how-tos/monitor-workflows/use-the-visualization-graph) shows the whole release.

The release covers these requirements:

- A merge to `main` tests that repository and publishes its commit. Deployment starts from an opted-in rebuild or from **Run workflow**.
- The product workflow freezes every repository, pushes one private image per program, and deploys the same digest list to each stage in order.
- Each stage runs its health checks, application tests, readiness waits, and metric checks. The next stage starts after those checks pass.
- A failed deployment or check restores the release running on that stage. A requested rollback restores its previous successful release. One stage changes, and application data stays unchanged.
- Each stage uses Docker, a virtual machine, or Kubernetes. The first failure goes to Slack or Teams.

Pravah follows these principles:

- Use GitHub Free for private repositories. GitHub supplies the accounts, run page, job queue, and logs.
- Reuse GitHub Actions, Git, GitHub Container Registry (GHCR), Docker, and Kubernetes. Pravah adds product rules, the generated workflow, stage records, and recovery.
- Keep shared behavior in `pravah-pipeline` and product configuration in `pravah-products`. Application code stays in its own repositories.
- Run jobs on a company computer. That computer holds the server login key and the kubeconfig.
- Deploy by image digest and keep every published image.

The [decisions](#v1-decisions-and-reasons) record the v1 choices. Later items stay in [future work](#v2-and-future-work). Controls that GitHub Team already provides are listed in [GitHub Team plan features](#github-team-plan-features).

## Onboard a new application

Pravah adds two shared repositories, `pravah-pipeline` and `pravah-products`. Keep each application's code in its existing repositories. No application needs its own deployment repository or a Pravah runtime dependency.

1. [Share the private workflows](https://docs.github.com/en/actions/how-tos/reuse-automations/share-with-your-organization) with the code repositories. Enable the build runner, grant the GitHub App access, and check [private image access](#private-image-access) for the products repository and targets.
2. Add tests and dependency lock files to each code repository. Include a [Dockerfile](https://docs.docker.com/reference/dockerfile/) and `deploy/<program>/` settings for each running program. Libraries need neither.
3. Add `.github/workflows/publish.yml` to each code repository. Call the shared Test and Publish workflow on pushes to `main`. Publish an initial version of every dependency.
4. Define `products/<product>.yml` in `pravah-products`. List `frontend`, `backend`, `library1`, `library2`, the programs, the ordered stages, the targets, and the automated checks. Set every `rebuild_on_merge` flag false when a release needs a deliberate start.
5. Run the [workflow generator](#generate-the-release-workflow). Submit the product file and `.github/workflows/<product>.yml` in one change. Validation checks the generated file. Merging it does not deploy.
6. Select **Actions → product workflow → [Run workflow](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/manually-run-a-workflow)** on `main`. The run deploys every listed stage, including production. Verify the graph and `deployments/<product>/` records. Enable a merge trigger when that same progression is acceptable.

## 1. Module boundaries

A repository holds code or release configuration. A Python package groups related modules inside `pravah-pipeline`.

### Module block diagram

Maintainers generate the workflow before a release. GitHub runs the jobs. The shared stage action is the only writer of deployment records.

```mermaid
flowchart TB
  frontendRepo["frontend"] --> publish
  backendRepo["backend"] --> publish
  library1["library1"] --> publish
  library2["library2"] --> publish
  subgraph products["pravah-products"]
    config["products/product.yml"]
    route["route.yml"]
    workflow["Generated product.yml"]
    rollback["rollback.yml"]
    records["deployments/product/ per stage"]
  end
  subgraph shared["pravah-pipeline"]
    publish["Test and Publish"]
    generator["Workflow generator"]
    build["Freeze, build and assemble"]
    stage["One stage: Promote, Deploy, Check, Rollback"]
    writer["Stage record adapter"]
  end
  config --> generator -->|Before dispatch| workflow
  publish -->|Publication| route
  config --> route
  route -->|Dispatch| workflow
  operator["Operator"] --> workflow
  operator --> rollback
  workflow --> actions["GitHub Actions: jobs, dependencies and logs"]
  rollback --> actions
  actions -->|Build jobs| build
  actions -->|Stage or rollback job| stage
  build -->|Push| images["GHCR: private images"]
  stage --> writer --> records
  stage --> target["Docker, VM or Kubernetes"]
  target -->|Pull by digest| images
  actions -->|First failure| chat["Slack or Teams"]
```

### Code repositories

Each repository owns its source, tests, dependency locks, build instructions, and target templates. Its publish workflow knows no product or stage names. One repository can supply several products. A product can combine several repositories.

### Pipeline library: `pravah-pipeline`

One Python distribution, `pravah-pipeline`, supplies the generator and release rules. [Reusable workflows](https://docs.github.com/en/actions/how-tos/reuse-automations/reuse-workflows#calling-a-reusable-workflow) and the shared action adapt those rules to Actions. Pin actions and workflows to full commit IDs. The generator emits calls, never copies of the step scripts.

### Package and module map

The import path joins the package and module names. The seven [step kinds](#3-shared-step-interfaces) are interfaces. They are not seven Python packages.

| Python package | Module | Existing feature or tool used | What Pravah adds and its public interface |
| --- | --- | --- | --- |
| `pravah` | `contracts` | Python types | Defines `ProductSpec`, `BuildPlan`, `Release`, `StageRecord`, and step results. No I/O. |
| `pravah.adapters` | `product_file` | YAML and Git revisions | `load(product, revision) → ProductSpec` validates configuration and resolves step names. Read only. |
| `pravah.pipeline` | `generator` | Actions job IDs, `needs`, `uses`, and `workflow_dispatch` | `render(spec, pipeline_revision) → Workflow` emits a deterministic graph. `verify` compares it with the committed workflow. |
| `pravah.pipeline` | `routing` | GitHub dispatch events and API | `affected(publication, products) → BuildRequest[]` selects unpinned, opted-in products and their workflow paths. |
| `pravah.pipeline` | `build` | Git history, Actions matrix, Docker Buildx, GHCR | `freeze(request, spec) → BuildPlan` selects inputs once. `assemble(plan, results) → Release` rejects incomplete or mixed results. |
| `pravah.pipeline` | `stage` | Job outputs, job-level concurrency, failure propagation | `deploy(stage, release, proof)`, `rollback(request)`, and `recover(snapshot) → StageResult` decide eligibility, transitions, and recovery for **one** stage. |
| `pravah.adapters` | `stage_file` | YAML, Git commits, and fast-forward pushes | `load(product, stage) → Snapshot` reads fresh state. `save(snapshot, change) → Snapshot` commits one stage after checking write preconditions. |
| `pravah.steps` | `deploy` | Docker, VM service manager, Kubernetes tools | `inspect(target)` and `apply(target, desired, managed)` compare and reconcile the full set of programs. |
| `pravah.steps` | `check` | HTTP, timers, test suites, and metrics endpoints | `run(checks, target, release, deadline) → CheckResult` requires every check to pass and reports the first failure. |

GitHub supplies [checkout, language setup, and workflow execution](https://docs.github.com/en/actions/get-started/understand-github-actions). Shared workflows use `actions/checkout`, [`actions/setup-python`](https://docs.github.com/en/actions/tutorials/build-and-test-code/python), [`actions/setup-node`](https://docs.github.com/en/actions/tutorials/build-and-test-code/nodejs), and `docker/build-push-action`. Pravah selects the inputs. No Python loop schedules the next job.

### Products repository: `pravah-products`

Maintainers own `company.yml` and `products/<product>.yml`. Company settings name the allowed targets, GHCR organization, notification channel, and default deadlines. Each product file names the `pravah-pipeline` commit that product calls, so changing one product's pin does not change another product. They contain no credentials. Only `stage_file` writes `deployments/<product>/<stage>.yml`, and it writes those records on the `deployments` branch. `main` holds configuration and workflows only. The generated workflow is derived from configuration, never from a stage record.

| Workflow | Trigger and inputs | Action |
| --- | --- | --- |
| `validate.yml` | Changes to configuration, generator pin, or workflow files | Validate the definitions and compare generated workflows. No deployment access. |
| `route.yml` | `repository_dispatch` with a publication | Verify the event and dispatch the matching product workflows on `main`. |
| `<product>.yml` | `workflow_dispatch` with a publication, or **Run workflow** without one | Freeze, build, assemble, then deploy and check each named stage in one run. |
| `rollback.yml` | **Run workflow** with product, stage, and expected current release ID | Restore one stage and stop. |

The [job summary](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-commands#adding-a-job-summary) links the publish and routing runs and lists source revisions, release ID, stage outcomes, and recovery results. Publish and routing run upstream. Promotion continues inside the product workflow.

### Runner computer

The computer hosts separate [self-hosted runners](https://docs.github.com/en/actions/concepts/runners/self-hosted-runners). Isolate application tests and builds from the deployment runner's credentials, workspace, and Docker socket. Restrict the deployment runner to `pravah-products`. Runner labels alone do not [isolate jobs](https://docs.github.com/en/actions/reference/security/secure-use).

The company computer owns the server login key, kubeconfig, GitHub App signing key, and chat webhook. GitHub Free private repositories lack [environment secrets](https://docs.github.com/en/actions/reference/workflows-and-actions/deployments-and-environments#environment-secrets). Keep credentials outside application jobs. Use a trusted job to mint short-lived [GitHub App installation tokens](https://docs.github.com/en/apps/creating-github-apps/authenticating-with-a-github-app/generating-an-installation-access-token-for-a-github-app) for cross-repository dispatch and private source reads. Limit each token to its operation and repositories. Resolve targets by name and limit Kubernetes identities to their namespaces.

Use the caller repository's [`GITHUB_TOKEN`](https://docs.github.com/en/actions/concepts/security/github_token) for local operations. Grant `contents: write` to the code repository's tag job and the products repository's stage writer. Grant `actions: write` to the router for dispatch. A [reusable workflow](https://docs.github.com/en/actions/reference/workflows-and-actions/reusing-workflow-configurations) cannot raise these [permissions](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax#permissions). Restrict workflow edits and deployment runner access to trusted maintainers. A writer with repository access is not confined by GitHub to one YAML path.

### Private image access

- **Push.** Publish private images under `ghcr.io/<organization>/<product>/<program>`. Give the build job in `pravah-products` `packages: write` on its `GITHUB_TOKEN`. Confirm the repository has Actions access to each existing image package. Jobs that only inspect images need `packages: read`.
- **Pull.** Give each deployment target read access to the required packages. For pulls outside Actions, use a read-only identity with a classic token scoped to `read:packages`. Use a [Docker credential store](https://docs.docker.com/reference/cli/docker/login/#credential-stores) or a [Kubernetes image pull secret](https://kubernetes.io/docs/tasks/configure-pod-container/pull-image-private-registry/) in the target namespace. Never put credentials in product files or manifests.
- **Restart.** A job token expires. Verify a fresh host or pod can pull a private digest after the workflow ends. Rotate target credentials independently of releases.

See [GHCR authentication](https://docs.github.com/en/packages/working-with-a-github-packages-registry/working-with-the-container-registry#authenticating-to-the-container-registry) and [package access](https://docs.github.com/en/packages/learn-github-packages/configuring-a-packages-access-control-and-visibility).

## 2. Data contracts and ownership

### Product definition

`products/<product>.yml` is the only hand-edited definition of the release. It contains no image lists, operation status, or approval fields. A program is a process that keeps running after deployment. Libraries and their dependencies go inside the program image.

| Configuration | Required fields and rules |
| --- | --- |
| Product | A unique name, the `pravah-pipeline` commit this product calls, repositories, programs, and one or more ordered stages. Two or more are typical. Reserve `route`, `rollback`, and `validate` for shared workflows. |
| Repository | Full name, `rebuild_on_merge`, and optional `pin` to a published full commit ID. Reject a pin with a true flag. All flags may be false. |
| Program | Unique name, home repository, dependency repositories, Dockerfile path, and path to its run settings. All referenced repositories must be declared. |
| Stage | Stable name, one `deploy` implementation, a target, a nonempty ordered `checks` list, and positive `timeout_seconds`. Each later stage starts after the previous stage passes. |
| Target | Docker needs a host. A VM needs a host and service names. Kubernetes needs a context and namespace. Each managed resource belongs to one product and stage. |

Use canonical lowercase names for paths and concurrency groups. Reject duplicates, ambiguous names, unknown implementations, and incomplete targets before dispatch. Reordering stages preserves their records by name. Renaming, removing, or retargeting a stage with live resources or pending work requires explicit reconciliation. Generation never deletes state or workloads.

A merge to `library1` starts a build when its flag is true. `backend` is false and unpinned, so the next build takes its newest publication. `library2` is pinned, so its commit changes only when the pin changes. `frontend` and `backend` are the programs. Alpha uses Docker. Beta and production use separate Kubernetes namespaces.

### Single-stage behavior

A single-stage product runs one deployment job after assembly. Checks, recovery, and later rollback work as usual. There is no Promote call.

**Checks run after deployment.** A production-only product exposes the release before those checks pass. If a merge must never change live software, set every flag false and start releases manually. This also applies to multi-stage products with that policy. Earlier checks reduce risk but do not require a person to approve production.

### Build inputs and outputs

| Record | Owner or producer | Contract |
| --- | --- | --- |
| `Version` | Publish in the code repository | Repository, full tested commit ID, and Git tag `sha-<full-commit-id>`. |
| `Publication` | Code repository workflow | Version and source run ID. The repository and commit identify the event across retries. |
| `BuildRequest` | Router or manual dispatch | Product, event key, and triggering version if present. A manual request uses the workflow run ID, not its attempt number. |
| `BuildPlan` | Freeze job | Request, product and relevant company settings at a Git revision, configuration fingerprint, workflow and steps revisions, programs, and one exact commit per repository. |
| `ImageRef` | Build image | Private path and digest, for example `ghcr.io/<organization>/<product>/backend@sha256:<digest>`. Metadata records source commits, dependency versions, and settings revision. |
| `Release` | Assemble job | Sorted list of unique program names and their `ImageRef` values. Its ID is SHA-256 over UTF-8 lines of `name digest`, each ending in a newline, sorted by program name. |
| `StageResult` | Stage job | Outcome, release ID, and the committed operation ID. A successful job passes the immutable release and this proof to its immediate successor. |

### Why deploy by digest

A [Git tag](https://git-scm.com/docs/git-tag) marks a tested source commit in the **code repository**. Without this marker, choosing the newest published dependency would depend on reconstructing successful tests from run history. Pravah never moves a publication tag. Git itself permits a privileged writer to replace or delete it, so verify the tag against the full commit ID.

A [Docker digest](https://docs.docker.com/dhi/core-concepts/digests/) identifies the image content. A Docker tag can be reassigned. V1 pushes by digest and needs no Docker tags for builds, stages, or rollback. The release ID identifies the complete set of programs, not an individual image. Neither Git nor the registry knows which set passed a stage's checks.

### Stage record

`deployments/<product>/production.yml` on the `deployments` branch owns that stage's history. It does not describe alpha or copy the stage definition. A missing record means `empty` only for a new stage whose target has no managed programs. A deleted record with prior history requires reconciliation.

| Field | Meaning and update rule |
| --- | --- |
| `image` | Last verified list of program names and digest references. It stays unchanged during deployment and checks. |
| `previous_image` | The distinct successful list displaced by the last verified change to `image`. Both lists start empty. A single program still uses a list. |
| `image_origin` | `deploy` or `rollback`, set only when `image` changes. Empty before the first success. Recovery and retries cannot reopen a consumed rollback. |
| `state` | `empty`, `applying`, `ok`, `restoring`, `restored`, or `broken`. Only `ok` with the expected operation and release permits promotion. |
| `pending` | Request key, operation ID, kind, `starting_release`, `proposed_release`, `restore_target` if selected, target identity, configuration revision, and run link. Retain on `broken`. |
| `last_operation` | Completed request key, operation ID, kind, outcome, release ID, and run link. Stage file history preserves older keys. |

`Snapshot` pairs the validated stage record with its file revision and the branch head used to read it. For a promotion, include the predecessor's operation and release IDs as write preconditions. The stage job reads current records from the `deployments` branch, not the checkout that triggered the run.

A successful deployment normally makes **two stage commits**. The first records `applying` and `pending` before changing the target. The second records `ok` and clears `pending` after verification. Individual checks appear in the run log. Recovery adds a `restoring` commit before changing the target again.

## 3. Shared step interfaces

A caller supplies **kind, implementation name, and inputs**. Those inputs belong to the product, and programs in one product can differ. The platform ships the common implementations. When none fits, the product names a command and the application repository supplies the script. The platform runs that script and still owns the stage result. Reusable workflows select Test, Publish, and Build image. `product_file.load` validates Deploy and Check choices. The stage action selects Promote and Rollback. Each step returns a status, the output below, and a reason on failure. Credentials stay outside product inputs.

| Kind | Implementation | Input | Output |
| --- | --- | --- | --- |
| Test | `python-unit`, `typescript-unit` | Pinned checkout and test selection | Test result and report link |
| Publish | `git-tag` | Tested repository and `main` commit | `Version` with the published Git tag |
| Build image | `dockerfile` | Program, frozen inputs, Dockerfile path, and registry destination | `ImageRef` and recorded versions |
| Deploy | `docker`, `vm`, `kubernetes` | Target, desired release, and programs managed by this stage | Observed image references and readiness per program |
| Check | `health`, `wait`, `running-program`, `metric`, `all` | Target, expected release, check settings, and deadline | Pass or first failure with observation |
| Promote | `auto` | Immediate predecessor, destination, expected release and operation IDs, configuration fingerprint | Eligibility or rejection with reason. No rebuild. |
| Rollback | `previous-release` | Stage snapshot, operation kind, expected current release ID | Complete starting list for recovery or previous list for a request. Reject an unavailable rollback. |

Rollback selects the list. The stage action uses the same Deploy and Check implementations for rollout, automatic recovery, and requested rollback.

### Automated checks

The ordered list means `all`. Stop at the first failure. Bound the whole list by the stage deadline. Reserve separate time for recovery before the Actions job timeout.

- `health` requests a product-configured URL and expects a product-configured status. It retries every `retry_seconds` until the stage deadline. Programs in one product can use different addresses, statuses, and intervals.
- `command` runs a script from the named program's checkout, with no deployment credentials. Exit 0 passes. The product sets `retry_seconds`. The platform does not deploy, restart, or restore from inside that script.
- `running-program` runs a named application test suite against the deployed release. Run application test code without deployment credentials.
- `wait` observes readiness throughout a fixed interval. The job occupies its runner and stage group during the wait.
- `metric` samples a named read-only metrics source at a configured interval. Require fresh samples to satisfy the comparator and threshold for the observation window. A breach, missing data at the deadline, or an unreadable source fails the check.

For example, beta can require a successful health response, a `backend` application test, and an error rate below 1% for five minutes. The metric is a bounded deployment check. An alarm after the run belongs to future work.

### Target behavior

Each deploy implementation supports `inspect(target) → ObservedRelease` and `apply(target, desired, managed) → DeployResult`. Read settings at the source revision recorded in each image. Do not use the latest copy on `main`. Restrict changes to resources owned by this product and stage.

- **Docker** [pulls by digest](https://docs.docker.com/reference/cli/docker/image/pull/#pull-an-image-by-digest-immutable-identifier), replaces the named containers, and verifies the running image and health of each container.
- **VM** transfers the pinned service settings. The service manager runs the image as a managed process using a container runtime. Verify the active service and digest. The VM needs registry access.
- **Kubernetes** fills the pinned templates with [image digests](https://kubernetes.io/docs/concepts/containers/images/#image-names) and [applies the manifests](https://kubernetes.io/docs/reference/kubectl/generated/kubectl_apply/) in the configured context and namespace. Check [rollout status](https://kubernetes.io/docs/reference/kubectl/generated/kubectl_rollout/kubectl_rollout_status/) and verify the ready workloads match the requested release. A timeout counts as failure.

All targets must reach the registry. Validate access before deployment. When applying a smaller list, remove only programs owned by the stage that are absent from the desired list. Never remove unrelated resources.

## 4. Control flow

### Generate the release workflow

GitHub can [expand a matrix from earlier outputs](https://docs.github.com/en/actions/how-tos/write-workflows/choose-what-workflows-do/run-job-variations#using-an-output-to-define-two-matrices). It cannot use those outputs to add arbitrary job IDs or rewrite [`needs`](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax#jobsjob_idneeds) in the active run. See [expression context availability](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#context-availability). `max-parallel: 1` limits simultaneous jobs but [does not guarantee matrix order](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax#using-job-outputs-in-a-matrix-job). This is a workflow syntax constraint, not a Free plan restriction.

1. When a maintainer changes the product definition or the pinned generator, load and validate the configuration. Use the same pinned generator locally and in CI.
2. Emit a dispatchable `.github/workflows/<product>.yml`. Give freeze, build, and assemble distinct jobs. Only independent program builds use a matrix.
3. Emit one named job for each stage. The first needs assembly. Each later job needs the previous stage. Pass the stage name, release, and predecessor result to the shared action. Set the [stage concurrency group](#product-queue-and-recovery) on the job.
4. Commit the generated workflow with its inputs. `validate.yml` regenerates in memory and rejects any difference. At release start, verify the committed graph again. Never grant deployment jobs permission to [edit workflow files](https://docs.github.com/en/rest/repos/contents#create-or-update-file-contents).
5. Dispatch only after the workflow exists on the [default branch](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#workflow_dispatch). Stage commits neither regenerate workflows nor dispatch releases.

Inserting a stage between beta and production adds that stage's job and changes production's dependency. The product file is the only stage list. The generator emits one job for each configured stage. The generated file and matrix must fit [Actions limits](https://docs.github.com/en/actions/reference/limits).

### Happy path

The box is the single release run visible in Actions. Each named stage includes deployment, checks, and the verified state commit. A green build alone cannot advance a stage.

```mermaid
flowchart TB
  merge["Merge library1 to main"] --> publish["Test and publish library1"]
  publish --> match{"Product opted in?"}
  match -->|No| later["No product release"]
  match -->|Yes| freeze
  manual["Run workflow on main"] --> freeze
  subgraph run["One product release in GitHub Actions"]
    freeze["Freeze frontend, backend, library1, and library2"] --> frontend["Build frontend"]
    freeze --> backend["Build backend"]
    frontend --> assemble["Verify both digests and assemble one release"]
    backend --> assemble
    assemble --> alpha["Alpha"]
    alpha -->|Pass| beta["Beta"]
    beta -->|Pass| production["Production"]
    production -->|Pass| done["Release complete"]
  end
```

### Publish on merge

1. On a [push to `main`](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#push), check out that exact commit and run Test. A failed test sends a notification and stops publication. A direct push also triggers this workflow.
2. Publish `sha-<full-commit-id>` in the code repository. Accept an existing tag only if it points to that commit. Never move the tag.
3. Send the `Publication` to `pravah-products` with the [repository dispatch API](https://docs.github.com/en/rest/repos/repos#create-a-repository-dispatch-event). Acknowledgment means the event arrived, not that a release succeeded.

### Dispatch a rebuild

1. `route.yml` verifies the sender, source repository, `main` commit, publication tag, and passing Test job against GitHub. Reject unverified payloads.
2. Select every product that lists the repository with `rebuild_on_merge: true` and no pin. An unmarked repository still publishes. Its changes wait for the next build unless pinned.
3. [Dispatch the generated workflow](https://docs.github.com/en/rest/actions/workflows#create-a-workflow-dispatch-event) on `main` once per match. Retry failed deliveries with the same product and event key. A manual dispatch enters the same freeze job without a triggering version.
4. Recheck the trigger and configuration in the product run. Stop stale or duplicate requests. Dispatch is not exactly once. Two builds may overlap, but the stage writer must not apply one request twice.

### Freeze inputs and assign image IDs

1. Freeze the configuration and steps revisions for the run. Fingerprint the release inputs, not the branch head. Stage writes and unrelated product edits must not invalidate the plan.
2. Select the triggering commit for its repository. For every other repository, use its pin or the newest published commit along `main` history. Verify each tag against the selected commit. Stop if a publication is missing. Do not sort tags by name or build completion time.
3. Start one matrix job per program. Check out the frozen source and dependencies. Give [`docker/build-push-action`](https://docs.docker.com/build/ci/github-actions/) the program's explicit build context and Dockerfile. The default repository would be `pravah-products`. Include version and settings metadata.
4. Use the [Buildx registry exporter](https://docs.docker.com/build/exporters/image-registry/) with `push-by-digest=true`. Capture the returned digest, pair it with the private GHCR path, and verify that reference is readable. Never derive a digest from a commit, job number, or local image ID.
5. Upload a small [result artifact per program](https://docs.github.com/en/actions/how-tos/write-workflows/choose-what-workflows-do/run-job-variations#using-an-output-to-define-two-matrices) keyed by run, attempt, and program. Never upload image bytes. A shared matrix output can lose earlier values.
6. Assemble exactly one matching result per expected program for the same plan and attempt. Reject duplicates, missing results, unexpected paths, or mismatched metadata. Retry the whole matrix if a build fails. Calculate the release ID and pass the list to the first stage. Later stages never rebuild or resolve inputs again.

### Walk the stages

1. GitHub starts the first stage after assembly. Each later job waits for its immediate predecessor to succeed. A failed or skipped prerequisite blocks subsequent deployment jobs.
2. Acquire the destination's job concurrency group. Load the latest stage record, reconcile interrupted work, and compare the frozen configuration with the current definition. Reject a changed definition before a new deployment.
3. Reject a delayed first-stage build that would replace a newer accepted unpinned source revision with an ancestor. Use the source commits recorded in the images, not queue order. Later jobs perform the [promotion check](#promote-without-rebuilding).
4. Inspect the target. It must match `image` or be verified empty. Stop on unexplained drift. Confirm that all proposed and recovery digests and their settings are available.
5. Commit `pending` and `applying` with the [stage update protocol](#update-one-stage-record). Apply the whole list. Verify the observed digests and readiness, then run every configured check. On failure, [recover this stage](#recover-a-failed-deployment-or-request-a-rollback).
6. After success, if the list changed, move `image` to `previous_image`, save the verified list in `image`, and set `image_origin: deploy`. An identical list leaves all three fields intact. In the same commit, record `ok` and `last_operation` and clear `pending`.
7. Only after the push succeeds, return the verified release and operation ID as [job outputs](https://docs.github.com/en/actions/how-tos/write-workflows/choose-what-workflows-do/pass-job-outputs). GitHub releases the next dependency. The final stage ends the run.

### Promote without rebuilding

1. GitHub waits for `needs` and the destination group. This wait takes no runner. A timed Check runs on a runner. Neither requires a human response.
2. Before saving the destination's `pending` record, read the immediate predecessor from the same Git snapshot. Require `ok`, the exact release ID, and the operation ID returned by the preceding job. Reject a skipped, restored, superseded, or still-changing source.
3. Commit the destination claim against that snapshot. If the branch moves, check eligibility again. Once accepted, finish that attempt with its frozen list. A later upstream change does not undo a deployment already in progress. Each following job checks its own predecessor afresh.

For example, beta waits for a runner after alpha passes B. If alpha starts C before beta claims B, beta rejects B. It cannot substitute C or deploy an older list. C has its own run.

### Recover a failed deployment or request a rollback

Automatic recovery runs inside the failed job while it owns the stage. A requested rollback is an independent job in the same stage group. Neither path promotes the restored release.

```mermaid
flowchart TB
  failure["Deploy or Check fails"] --> alert["Stop promotion and notify Slack or Teams"]
  alert --> startList["Select pending.starting_release"]
  request["Operator requests rollback"] --> guard{"Eligible stage, matching ID and previous list?"}
  guard -->|No| reject["Reject without changing the stage"]
  guard -->|Yes| previous["Select previous_image"]
  startList --> record["Save restore target and mark restoring"]
  previous --> record
  record --> empty{"Was the stage empty?"}
  empty -->|Yes| clean["Remove only resources created by this attempt"]
  clean --> cleared{"Verified empty?"}
  cleared -->|Yes| initial["Record empty"]
  empty -->|No| restore["Reapply the full list with the same Deploy step"]
  restore --> check{"Deployment and checks pass?"}
  check -->|Yes| ok["Record restored and clear pending"]
  check -->|No| broken["Record broken, keep pending and alert an operator"]
  cleared -->|No| broken
```

1. On deployment or check failure, stop promotion and select `pending.starting_release`. Send the product, stage, failing step, reason, and run link to [Slack](https://docs.slack.dev/messaging/sending-messages-using-incoming-webhooks/) or [Teams](https://support.microsoft.com/en-us/office/create-incoming-webhooks-with-workflows-for-microsoft-teams-8ae491c7-0394-4861-ba59-055e33f75498). Notification failure never blocks recovery.
2. For an explicit rollback, reconcile the stage and check for a duplicate request first. Require the expected current ID, a matching running target, `image_origin: deploy`, and a nonempty `previous_image`. Verify all selected images are available. Select the whole previous list.
3. Save `pending.restore_target` and `restoring` before reapplying the selected list and its pinned settings. For a failed first deployment, remove only resources created by that attempt. Verify emptiness before recording `empty`.
4. Run the same checks on a nonempty restore. Automatic recovery preserves both lists and `image_origin`. Explicit rollback swaps the two lists and sets `image_origin: rollback`. Mark `restored`, record the operation, and clear `pending`. Only a fresh successful deployment can reopen promotion.
5. If restoration or cleanup fails, mark `broken`, keep `pending`, and send an urgent alert. Do not recursively roll back a rollback. If Git is unavailable, the last durable `pending` record still blocks new work.

A recovered deployment still fails its GitHub job, so all later stages stay skipped. A verified operator rollback succeeds. Neither operation changes another stage or application data.

### Why the previous Git commit is not the rollback target

Even with one file per stage, the commit before `ok` normally records `applying`, not a distinct successful deployment. [Git revert](https://git-scm.com/docs/git-revert) undoes file changes. It does not redeploy containers or verify the target. [Git history](https://git-scm.com/docs/git-log) could reconstruct a previous success only by interpreting Pravah's transitions.

GHCR stores image bytes. [GitHub linked artifacts](https://docs.github.com/en/code-security/concepts/supply-chain-security/linked-artifacts) can show per-artifact deployment metadata that an integration [supplies](https://docs.github.com/en/code-security/how-tos/secure-your-supply-chain/establish-provenance-and-integrity/upload-linked-artifacts). They do not automatically identify the last two **complete sets** that passed this stage's checks. Actions build artifacts can expire. `previous_image` records that answer alongside `image` in Git, without a database.

Suppose production runs B and its `previous_image` is A. Release C updates `backend` but fails while updating `frontend`.

1. **Automatic recovery** restores both programs from B, the list saved at the start of C. Production still records A as its previous successful release.
2. **Requested rollback** can now move production from B to A. It reads production's `previous_image` and leaves beta and application data unchanged. Repeating the same request cannot switch the stage back to B.

## 5. Storage and operational controls

### Storage and backups in v1

- **GitHub Actions** queues jobs and owns run status, logs, summaries, and rerun history. Logs and matrix artifacts expire under [retention settings](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/download-workflow-artifacts). They are not rollback records.
- **GitHub repositories** hold source, publication tags, configuration, workflows, and stage records. Each stage file stores the current and previous digest lists with the operation state. Git history is the deployment audit trail. The record is the last verified state. Only target inspection establishes what is running now. GHCR stores the image bytes, not which stage passed them.
- **GHCR** stores every published version of every program image. V1 has no cleanup job or age limit. Git history and GHCR retention do not change the one-step rollback rule.
- **The runner computer** holds credentials and tool configuration. Workspaces and caches are disposable. Replacing the runner requires reinstalling tools and reissuing credentials, not recovering a local release database.

**Limits.** GitHub [currently provides free storage and bandwidth for container images](https://docs.github.com/en/billing/concepts/product-billing/github-packages#free-use-of-github-packages). This policy can change. [Actions artifacts](https://docs.github.com/en/billing/concepts/product-billing/github-actions) count separately. Keep matrix results short-lived and disable unneeded [Docker build record uploads](https://docs.docker.com/build/ci/github-actions/build-summary/).

There is no independent registry backup or log archive in v1. An offline runner delays deployments. A GHCR outage or expired pull credential can block restart or rollback. Git history cannot recover deleted image bytes. Never substitute another image for a missing digest.

A digest list is small. The cost of storing it in Git is commit contention on `pravah-products`, not file size. V1 keeps the digest with its stage state because rollback, recovery, and audit read one record. A later database can hold the whole stage record. It does not hold the digest by itself, and it does not hold image bytes.

### Product queue and recovery

All jobs that change a stage use one [job-level concurrency group](https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run/control-workflow-concurrency) in `pravah-products`, `pravah:<product>:<stage>`. Use the same key for deploy and rollback regardless of workflow, branch, or run. Set `queue: max` and `cancel-in-progress: false`. Hold the group through checks, recovery, and the final commit.

- **Parallelism.** `needs` orders stages within a run. Across runs, alpha and production for the same product may proceed independently if runners are available. Two jobs for the same stage wait for each other. A long check delays a rollback on that stage.
- **Capacity.** One job runs and up to 100 wait per group. The default replaces an earlier pending job. With `queue: max`, excess arrivals are canceled. GitHub orders by when each job entered the group, not dispatch time. A [self-hosted job can time out in the queue](https://docs.github.com/en/actions/reference/limits) after 24 hours.
- **Scope.** GitHub groups coordinate cooperating jobs in one repository. They cannot prevent manual Git edits or changes on a target. A canceled job that never starts cannot send its own alert. Inspect Actions and [rerun](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/re-run-workflows-and-jobs) only a still-valid request.

### Update one stage record

Separate files remove competing edits to the same YAML. They still share the `deployments` branch. If alpha and production both read revision R, the first push moves `deployments`. The second must preserve that commit.

1. Under the stage group, fetch `deployments`. Read the target file and its revision. Validate the expected operation, configuration, and any promotion or rollback preconditions.
2. Identify the operation by product, stage, kind, and request key. For rollback, use the request's run ID. Check `pending`, `last_operation`, and file history for retries. Return the recorded outcome for a completed request. A superseded result cannot authorize another stage. Start a new manual release to retry a recovered failure.
3. Write only `deployments/<product>/<stage>.yml`. Commit against the observed branch head with the operation ID and run link. Use a normal [Git push](https://git-scm.com/docs/git-push). Never force-push.
4. If the branch advanced, fetch the new head. If the intended commit already landed, return that result. Otherwise recheck the relevant file revisions and preconditions. Retry the single-file change on the new head only if they still hold. Bound retries and preserve unrelated commits.
5. Refuse a conflicting claim before touching the target. After a claim, complete only the saved operation against its original target and settings. If a final write cannot be confirmed, fail the job, notify the operator, and reconcile before any further change. Never promote an uncommitted result.

### Interrupted work

Before starting new work, inspect the target under the same stage group. A canceled process cannot be relied on to run cleanup. Git and deployment tools do not share a transaction.

1. For `applying`, compare observed digests with the proposed and starting lists. If the proposed list is complete, repeat all checks before recording success. If the original list is intact, verify it and close the failed attempt. Restore the original list after a recognized partial application or failed recheck.
2. For `restoring`, resume the saved restore target, not a newly selected `previous_image`. Verify the outcome before clearing `pending`.
3. For `broken`, an unreachable target, or unexplained resources, block new deployments. Require operator reconciliation and verification against the saved operation. Never guess the running version from Git alone.
4. Record the original operation's outcome. A later job cannot promote on behalf of a failed run. Re-evaluate any new request against the reconciled state.

## 6. Implementation acceptance checks

These are tests for the implementation, not results from a deployed system.

1. Generate workflows for one stage and for alpha, beta, and production. Insert a stage and verify the new `needs` chain. Change generated YAML by hand and verify validation fails. A stage-state commit triggers neither generation nor release.
2. Publish a shared dependency used by two products. Only the opted-in product starts. The other takes the new version on its next manual run. Verify all-false flags, an accepted published pin, and rejection of a pinned trigger.
3. Build a Python API and TypeScript web program. A failed build or missing matrix result must leave every target unchanged. Verify the successful run shows all stage jobs in order and uses identical digest lists on Docker, a VM, and Kubernetes.
4. Fail a health check, application test, readiness wait, and metric threshold separately. Verify recovery, skipped later jobs, a failed run, and the Slack or Teams notice. Simulate a failed webhook and verify recovery still runs.
5. Fail C halfway through deployment with B current and A previous. Verify both programs return to B. Request rollback to A twice and verify A remains. No other stage or database contents change.
6. Fail a first deployment and verify cleanup records `empty`. Fail a restore and verify `broken` blocks new work. Kill a job after application but before its final push. Verify reconciliation precedes the next attempt.
7. Run two writers on different stages from the same branch head. Both updates must survive. Queue a rollback behind a deployment of the same stage. Verify serialization and rejection of a stale expected release ID.
8. Supersede alpha while beta waits. Verify beta rejects the obsolete proof. Deliver the same event twice and rerun a completed operation. Neither repeats deployment nor rotates `previous_image`.
9. Pull an older untagged GHCR digest from a clean target after the build token expires. Verify read-only access and that a missing recovery image blocks a new deployment.

## V1 decisions and reasons

| Decision | Reason and consequence |
| --- | --- |
| Keep two shared repositories and GitHub's native run page. | Existing code repositories keep their own tests and publication. GitHub supplies identity, jobs, logs, and visualization without another service. |
| Generate one workflow per product before dispatch. | `needs` orders the stages and shows each one in the run. The product file is the only hand-edited stage list. |
| Support one or more stages. Promote automatically after all checks. | One run contains the build and every stage. A single stage ends after verification. |
| Allow all merge triggers to be false. | Teams can require a deliberate start. A true flag authorizes progression through every configured stage. Pins freeze inputs independently of triggers. |
| Keep Git publication tags and deploy only by GHCR digest. | Tags distinguish tested source commits. Digests prevent image substitution. A sorted release list keeps all programs together. |
| Separate configuration from one Git record per product and stage. | Deployments never edit the product definition. Two normal writes capture intent and verification without a database. |
| Serialize jobs per product and stage, then check Git revisions. | Unrelated stages can run concurrently. Rechecking predecessor identity prevents stale promotion. Git protects concurrent pushes to the same branch. |
| Recover the starting list on failure. Allow one explicit rollback to the previous successful list. | The two operations answer different questions. Neither a Git revert nor artifact metadata verifies a complete running release. |
| Support Docker, containerized VM services, and Kubernetes in v1. | The same image works on every target. Only the Deploy implementation changes. |
| Keep all private images and use company runners. | Retention protects rollback references. Existing hardware avoids hosted compute charges. Pull access and runner availability remain operational dependencies. |

## GitHub Team plan features

This section lists controls that [GitHub Team](https://docs.github.com/en/get-started/learning-about-github/githubs-plans) already provides for a private repository. Pravah does not implement these controls. Version 1 still assumes GitHub Free. The controls become available when the organization uses GitHub Team.

[Repository rulesets](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/about-rulesets) are available on private repositories with GitHub Team. A ruleset is a named set of rules for a branch or a tag. On GitHub Team, each repository gets its own rulesets. A ruleset that covers many repositories from the organization settings is an Enterprise feature.

### Require a pull request, and block force pushes

These are two separate rules on a branch ruleset. Both are GitHub Team features for a private repository. See [available rules for rulesets](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/available-rules-for-rulesets).

- [Require a pull request before merging](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/available-rules-for-rulesets#require-a-pull-request-before-merging) means a change reaches `main` only through a pull request. Opening the pull request is enough for this rule alone. The pull request does not need an approval unless a second setting asks for one.
- [Block force pushes](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/available-rules-for-rulesets#block-force-pushes) means GitHub rejects a push that rewrites commits already on `main`. This rule is on by default when a ruleset is created.

```mermaid
flowchart TB
  direct["Direct push to main"] --> rejectDirect["GitHub rejects the push"]
  force["Force push to main"] --> rejectForce["GitHub rejects the push"]
  pr["Open a pull request"] --> merge["Merge to main"]
```

### Features GitHub Team provides

| Feature | What GitHub does | Where Pravah can use it |
| --- | --- | --- |
| [Require a pull request before merging](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/available-rules-for-rulesets#require-a-pull-request-before-merging) | A change reaches the branch only through a pull request. | `main` on each code repository, on `pravah-pipeline`, and on `pravah-products`. |
| [Require approving reviews](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/available-rules-for-rulesets#require-a-pull-request-before-merging) | The pull request needs a set number of approvals before merge. A review from a named team can be required. | A code change, a product-file change, and a workflow change. |
| [Code owners](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/about-code-owners) | A `CODEOWNERS` file names the person or team for a path. GitHub requests that review. A ruleset can require the owner's approval before merge. | The product team owns `products/<product>.yml`. The platform team owns `pravah-pipeline` and the generated workflow. |
| [Require status checks to pass](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/available-rules-for-rulesets#require-status-checks-to-pass-before-merging) | The pull request cannot merge until the named checks pass. | Require the repository tests on a code repository. Require `validate.yml` on `pravah-products`. |
| [Block force pushes](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/available-rules-for-rulesets#block-force-pushes) | GitHub rejects a push that rewrites branch history. | `main` on every Pravah repository. |
| [Restrict deletions](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/available-rules-for-rulesets#restrict-deletions) | Only an actor on the bypass list can delete the branch or tag. | `main`, and tags named `sha-<commit>`. |
| [Restrict updates](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/available-rules-for-rulesets#restrict-updates) on a tag | Only an actor on the bypass list can move a matching tag. | Tags named `sha-<commit>` can be created and cannot be moved. |
| [Deployment branches](https://docs.github.com/en/actions/reference/workflows-and-actions/deployments-and-environments#deployment-branches-and-tags) | A job that names an environment runs only when the workflow ref matches the allowed branch. | Allow only `main` to deploy a stage. |
| [Environment secrets](https://docs.github.com/en/actions/reference/workflows-and-actions/deployments-and-environments#environment-secrets) and [environment variables](https://docs.github.com/en/actions/reference/workflows-and-actions/deployments-and-environments#environment-variables) | A job can read the secret or variable only when it names that environment. | Available on a private repository. Version 1 still keeps the server login key and the kubeconfig on the deploy computer. |
| [Organization secrets](https://docs.github.com/en/actions/how-tos/write-workflows/choose-what-workflows-do/use-secrets#creating-secrets-for-an-organization) | One secret can be shared with selected private repositories. | Available on GitHub Team. A private repository on GitHub Free cannot read an organization secret. |
| [Push rulesets](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/creating-rulesets-for-a-repository#creating-a-push-ruleset) | A push can be rejected by file path, file size, or file extension. | Available on a private repository. A path rule can reject `deployments/` on `main`, because stage records live on the `deployments` branch. |

The next diagram shows the rules Pravah would turn on. GitHub does not turn these rules on by itself.

```mermaid
flowchart TB
  subgraph code["Code repository"]
    codeMain["main: pull request, review, tests, no force push"]
    tags["sha- tags: create allowed, move and delete blocked"]
  end
  subgraph pipeline["pravah-pipeline"]
    pipeMain["main: pull request, platform review, no force push"]
  end
  subgraph products["pravah-products"]
    human["Product file and workflow: pull request, owner review, validate.yml"]
    stageWrite["Stage job writes deployments/product/stage.yml on the deployments branch"]
  end
  codeMain --> publish["Publish sha- tag"]
  publish --> tags
  human --> generate["Generated workflow on main"]
  generate --> deploy["Stage job names the environment"]
  deploy --> branch["Environment allows only main"]
  branch --> stageWrite
```

### Writes that a pull request rule would block

The stage job commits `deployments/<product>/<stage>.yml` directly to the `deployments` branch. `main` on `pravah-products` can require a pull request and `validate.yml` without blocking stage records. The publish job creates the `sha-<commit>` tag directly. [Require a pull request before merging](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/available-rules-for-rulesets#require-a-pull-request-before-merging) rejects a direct push. Leave the `deployments` branch open to direct pushes from the stage job. Protect `sha-` tags with restrict updates and restrict deletions. Leave tag creation allowed, so the publish job can still create the tag.

A ruleset can name a [bypass](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/creating-rulesets-for-a-repository#granting-bypass-permissions-for-your-branch-or-tag-ruleset) actor: a role, a team, or a GitHub App. The bypass list is part of the lock. If repository admins can bypass the rule, the lock is only as strong as that admin list.

### Not included on GitHub Team

These controls are not GitHub Team features for a private repository. [Environment protection rules](https://github.com/pricing) on a private repository require Enterprise. That includes a required reviewer on a stage, a wait timer, and a custom deployment protection rule. See [deployments and environments](https://docs.github.com/en/actions/reference/workflows-and-actions/deployments-and-environments#deployment-protection-rules).

## V2 and future work

### V2 priority: asynchronous manual approval

GitHub Free does not offer [required reviewers or environment wait timers](https://docs.github.com/en/actions/reference/workflows-and-actions/deployments-and-environments#required-reviewers) for private repositories. Polling for a person would occupy a runner and delay work on that stage. A second manual dispatch would split the single release view. V1 therefore supports automated checks only.

Explore an approval request in [GitHub Issues](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#issue_comment) with an event-driven continuation. Bind approval to the product, destination, predecessor operation, release ID, and configuration. Verify the approver and invalidate outstanding approval when a newer release supersedes it. A comment cannot add jobs to a finished run. Decide how to present linked runs, or evaluate native required reviewers on an eligible plan if one continuous graph is mandatory.

### Future extensions

| Item | Why deferred | Potential direction |
| --- | --- | --- |
| Independent second approver | V1 has no human approval boundary. A recorded actor alone does not prove independence. | Require a named approver distinct from the merger or requester. Evaluate enforcement with the approval design. |
| Review before testing or building | A workflow editor can remove this check on the current plan. | Check `main` membership and an approving PR before publication and release work, including manual starts. On GitHub Team, a required pull request review can enforce the review before merge. See [GitHub Team plan features](#github-team-plan-features). |
| Lock that a workflow editor cannot remove | Private [protected branches](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches) require a different plan. A separate policy service adds operational work. | Use enforced repository rules or a separately controlled checker that a workflow cannot bypass to deploy. GitHub Team can protect `main` on a private repository. See [GitHub Team plan features](#github-team-plan-features). |
| Image retention | Deleting a referenced digest breaks restart or recovery. V1 favors availability. | Consider the latest 10 distinct versions per program image plus all current, previous, pending, and active build references. Skip cleanup if any reference is unreadable. |
| Emergency deployment | V1 deploys the release assembled in that run, and it deploys the stages in order. A chosen digest skips the checks of the earlier stages. The right to make that choice belongs with the later approval work. | Add a manual workflow that names one stage and one digest for every program that stage runs. Verify the digests in GHCR, then deploy and record the complete list through the existing stage path. Leave every later stage unchanged. |
| Outside alarm starts rollback | An alarm may be delayed or refer to a superseded release. V1 checks only during deployment. | Authenticate Grafana, Prometheus Alertmanager, Datadog, PagerDuty, or Uptime Kuma events. Pass product, stage, expected release ID, and alarm link to the same guarded rollback path. |
| [Link and merge PRs across repositories](architecture.md#extension-points) | A partial merge can publish an incompatible set. There is no assumed atomic merge across repositories. | Explore linked checks, merge order, partial failure, and when to issue one build request. Leave the coordination mechanism open. |
| Stage-record database | Digest lists are small, and each Git commit audits the change. A database is another service to run, secure, and back up. | Move `image`, `previous_image`, and the operation state together when pushes to `pravah-products` contend or operators need to find every stage running a digest. Keep product configuration in Git and image bytes in GHCR. |
| Additional runners or archives | Current volume fits GitHub retention and one company computer. | Add isolated runners for capacity. Export logs or back up images only when retention or registry availability requires it. |
| More languages, targets, or source version formats | The initial programs use Python, TypeScript, and one image format. | Add named step implementations, including semantic version publication if needed. Keep the stage contract unchanged. |
