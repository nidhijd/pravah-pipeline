# Pravah: release architecture

Pravah is a [CI/CD](https://www.redhat.com/en/topics/devops/what-is-ci-cd) platform. It builds, tests, and ships code. People use [GitHub Actions](https://docs.github.com/en/actions/get-started/understand-github-actions) to start jobs, rerun them, and read why they failed. Jobs run on a laptop or another computer the company already owns. Pravah does not need AWS.

See the [Pravah low-level design](low-level-design.md) for the module diagram, Python package map, and release and recovery flows.

A product has **one or more stages**. Most products have at least two, such as test and production. A sandbox can run in a single stage. Billing uses four stages in the example below.

## Requirements

- One body of code lives in one repository. You do not split it into a code repository and a second repository that only deploys it.
- One repository can be part of several products. One product can ship several repositories together.
- A release is the running program with its dependencies built in. Shipping may change one repository or several. The database is not part of the release.
- Each product has an ordered list of stages. A stage is one place that product runs.
- A merge to `main` publishes a new version of that repository. Publishing alone does not deploy it.
- A merge to a repository marked `rebuild_on_merge: true` starts one product run. That run deploys every stage after that stage's checks pass, including production. A repository left false joins the next run unless it is pinned. Every flag may be false. Then only **Run workflow** starts a release. Editing the product file leaves every stage unchanged.
- A check can be a health address, a wait, a test of the running program, a metric sample, or several checks that all have to pass. A failed deploy or check restores the release that was running on that stage before the attempt. Later stages in that run do not start. A later rollback request restores the last successful release before that one. No other stage changes, and the database does not change.
- The first failure message goes to Slack or Teams, whichever you already use.
- A stage runs on Docker, on a virtual machine, or on Kubernetes. Kubernetes is in version 1. The cluster can be on your computer or on another machine you already run.
- Shared steps live in one place. A product picks an implementation by name.
- You do not host your own open-source website for starting jobs and reading logs. GitHub's website does that. The jobs still run on your computer.
- You do not pay GitHub at the start.

## Names

- A repository is one body of code on GitHub.
- A package groups related Python modules inside Pravah. A repository can contain several packages.
- A version is the git tag of one tested commit. The tag is `sha-` plus the full commit id, and it never moves.
- A product is one thing you run, made from one or more repositories.
- A program is one process that keeps running, such as an API or a web server. It is not a repository. Each program is built into one image. A product with one process has one program.
- A stage is one place that product runs. The product file lists stages in order.
- A pipeline is the complete workflow that orchestrates one product's release steps. `pravah-pipeline` is the library that defines that workflow. The generated workflow in `pravah-products` is the pipeline for one product.
- A release is the image, or the list of images, running for one product at one stage.
- The runner is the program on your computer that does the job GitHub starts.

## Proposed approach

GitHub holds the code, the accounts, and the run page. The company installs [self-hosted runners](https://docs.github.com/en/actions/concepts/runners/self-hosted-runners) on its computer. GitHub starts the jobs. [Self-hosted compute is free](https://docs.github.com/en/billing/concepts/product-billing/github-actions).

You keep three kinds of repository.

- Each code repository holds its code, its tests, and a workflow that tests and publishes a version. That workflow is not the product pipeline.
- The `pravah-pipeline` repository is the library for the product pipeline. It holds the generator, the stage rules, and the deploy and check implementations.
- The `pravah-products` repository holds one generated workflow per product, one product file, and one record per stage. The product file is configuration. The stage job writes `deployments/<product>/<stage>.yml` on the `deployments` branch.

The build runner pushes one private image per program to [GitHub Container Registry (GHCR)](https://docs.github.com/en/packages/working-with-a-github-packages-registry/working-with-the-container-registry). Docker, virtual machines, and Kubernetes pull from `ghcr.io` by [image digest](https://docs.docker.com/dhi/core-concepts/digests/). Pravah keeps every published image in v1. The stage record is what says where each image runs.

### Where Pravah runs

```mermaid
flowchart TB
  subgraph github["GitHub"]
    code["Code repositories"]
    pipeline["pravah-pipeline: release workflow library"]
    products["pravah-products: workflows, product files, stage records"]
    actions["Actions: run controls and logs"]
    registry["GHCR: private images"]
    code -->|Push to main| actions
    products -->|Product workflows| actions
  end
  subgraph host["Company computer"]
    build["Build runner"]
    deploy["Deployment runner"]
    access["Server login key and kubeconfig"]
    access --> deploy
  end
  actions -->|Build jobs| build
  actions -->|Deployment jobs| deploy
  pipeline -->|Pinned workflow or action| actions
  build -->|Push images| registry
  deploy -->|Commit stage records| products
  deploy -->|Deploy by digest| target["Docker, VM or Kubernetes"]
  target -->|Pull by digest| registry
```

### What the product file holds

The product file defines repositories, programs, stages, targets, and checks. Image lists live in the stage record.

- The repositories in the product, which of them rebuild the product on merge, and any pin.
- Each program, its repository, its dependencies, its Dockerfile, and its settings path.
- Each stage's name, deploy implementation, target, timeout, and checks, in order.
- For a Kubernetes stage, the cluster context and the namespace.

One run walks every stage in that order. Each stage job deploys the same images and runs that stage's checks. The next job starts when the previous job succeeds. A single-stage product has one deployment job and stops after its checks. Each stage record holds one image id per program. Rollback restores the previous list for that stage.

A production-only product deploys, then runs checks, so the new release is reachable before the checks pass. The same order applies to every stage. Set every `rebuild_on_merge` flag false when a merge must leave the stages unchanged. **Run workflow** is then the only start. See [single-stage behavior](low-level-design.md#single-stage-behavior).

The example below uses a placeholder organization and commit ID.

```yaml
product: billing
repositories:
  - name: company/billing-api
    rebuild_on_merge: true
  - name: company/billing-web
    rebuild_on_merge: false
  - name: company/shared-auth
    rebuild_on_merge: false
    pin: "0123456789abcdef0123456789abcdef01234567"
programs:
  - name: api
    repository: company/billing-api
    dependencies: [company/shared-auth]
    dockerfile: Dockerfile
    settings: deploy/api
  - name: web
    repository: company/billing-web
    dependencies: []
    dockerfile: Dockerfile
    settings: deploy/web
stages:
  - name: alpha
    deploy: docker
    host: runner
    timeout_seconds: 120
    checks:
      - type: health
        address: http://127.0.0.1:8080/health
  - name: beta
    deploy: kubernetes
    context: company
    namespace: billing-beta
    timeout_seconds: 300
    checks:
      - type: health
        address: http://billing-beta.company/health
  - name: gamma
    deploy: kubernetes
    context: company
    namespace: billing-gamma
    timeout_seconds: 300
    checks:
      - type: health
        address: http://billing-gamma.company/health
  - name: production
    deploy: kubernetes
    context: company
    namespace: billing-production
    timeout_seconds: 300
    checks:
      - type: health
        address: http://billing.company/health
```

People configure the repositories, programs, stages, targets, and checks. The pipeline records the attempt in that stage's file before deployment. It changes `image` and `previous_image` only after verification. The [low-level design](low-level-design.md#stage-record) defines the stage record.

### How a change moves

This example shows one successful billing release. Each arrow is the next job in the same run, after that stage's checks pass. No stage rebuilds the images.

```mermaid
flowchart TB
  merge["Merge billing-api to main"] --> publish["Test and publish a version"]
  publish --> build["Build and push one image per program"]
  build --> alpha["Alpha: Docker"]
  alpha -->|Checks pass| beta["Beta: Kubernetes"]
  beta -->|Checks pass| gamma["Gamma: Kubernetes"]
  gamma -->|Checks pass| prod["Production: Kubernetes"]
```

1. Someone merges to main.
2. That repository's workflow runs tests and publishes a version.
3. The product workflow starts when the merged repository has `rebuild_on_merge: true`. A repository left false waits for the next run. A repository with `pin` stays on that commit. It does not start a run, and later runs keep that commit. When every flag is false, a person starts the generated workflow with [**Run workflow**](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/manually-run-a-workflow).
4. The run builds one image per program from its Dockerfile and declared dependencies. It pushes each image to GHCR and collects the digests before deploying any program.
5. It deploys the images to the first stage and runs that stage's checks. `image` stays the last release that passed until the new checks pass. Then the old `image` becomes `previous_image`, and `image` becomes the new release.
6. Each later stage is the next job in that run. GitHub starts it when the previous job succeeds. The job accepts the release only when the previous stage record is `ok` for that release. It deploys the same images.
7. If deployment or checks fail, Pravah restores the entire list that was running on that stage before the attempt. Later jobs in the run do not start. No other stage changes.

The registry does not record which stage uses which image. The stage file does. Until checks pass, `image` still identifies the last successful release. A rollback requested after a successful deployment selects `previous_image` instead.

### Steps

The pipeline names the release steps. It does not copy their scripts. Each kind in `pravah-pipeline` can have more than one implementation.

- Test. Python unit tests or TypeScript unit tests, before a version is published.
- Publish. Writes one [Git tag](https://git-scm.com/docs/git-tag), `sha-` plus the full commit ID. Pravah never moves it.
- Build image. The `dockerfile` implementation uses [Docker Build with GitHub Actions](https://docs.docker.com/build/ci/github-actions/) and records the versions inside the image.
- Deploy. Docker on your computer, the same image on a virtual machine, or Kubernetes. The virtual machine runs the image in a container. The Kubernetes implementation sets the image id in the manifest from the code repository and applies it to that stage's namespace. The kubeconfig stays on the deploy computer.
- Check. A health address, a wait, a test of the running program, a metric sample, or a list of checks.
- Promote. Confirms the previous stage passed this release and this operation. The same images continue to the next stage.
- Rollback. Deploys the previous image, or the previous list, for one stage.

A code repository uses Test, then Publish. The pipeline builds the images, pushes them to the registry, then deploys and checks each stage in order. Recovery and requested rollback use that stage's same Deploy implementation.

### Benefits

- Code, login, and the run page stay on GitHub. Deploys run on your computer, so the free cap on GitHub-hosted minutes is not the limit.
- A new stage is another entry in the product file. Regenerating the workflow adds that stage's job and points the following stage at it. A new language or host is a new implementation in `pravah-pipeline`.
- A failed attempt restores the release saved at the start of that attempt. A requested rollback restores `previous_image`.

### Costs

- GitHub Free for private repositories does not include [protected branches](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches) or [environment secrets](https://docs.github.com/en/actions/reference/workflows-and-actions/deployments-and-environments#environment-secrets). A workflow editor can remove an optional review step. Keep server login keys on the deploy computer.
- You rely on GitHub to show runs and to start jobs.
- Targets need network access and read permission to pull private images from GHCR, including during rollback. GitHub [currently provides free container image storage and bandwidth](https://docs.github.com/en/billing/concepts/product-billing/github-packages#free-use-of-github-packages). Actions artifacts have a separate storage allowance.
- A rollback waits behind existing runs for the same stage. GitHub can cancel requests when the queue fills. See [queue limits and recovery](low-level-design.md#product-queue-and-recovery).

## Other approaches

People usually compare the following systems with GitHub. Version 1 stays on GitHub because the code and the accounts are already there.

| Approach | What you get | What you give up |
| --- | --- | --- |
| GitHub, runner on your computer | The run page, accounts, GHCR, and shared steps for Docker, virtual machines, and Kubernetes | Free private repositories cannot require reviews. New image pulls depend on GHCR. |
| Jenkins on your computer | A free controller, plus plugins for GitHub, tests, and Kubernetes | You patch the controller and the plugins. Pipelines drift apart unless shared libraries are enforced. The run page is a second system. |
| GitLab on your computer | A website you host, and a button that rolls back an environment | A second system to run. Pulling private GitHub repositories into its jobs is paid. Required approval before a stage is paid. An outside alarm that starts rollback is a higher paid tier. |
| CircleCI or Buildkite | A hosted run page. Buildkite runs jobs on agents you install. CircleCI runs jobs on their machines, and can also use your agents | You pay after the free allowance. The steps and the product file move into their format. |
| Argo CD | A Kubernetes view of what is deployed, and a rollback of that deploy | It does not test, publish, or build images. You still need GitHub, Jenkins, or GitLab in front of it, and you run another system. |
| A website you build | Any rule you want, including a review before build, on a laptop | You build accounts, a queue, and a run page before the first product ships. This design does not build that website. |

## Version 1

- The sample product lists alpha, beta, gamma, and production. Each product names its own ordered list.
- One run deploys every listed stage after that stage's checks pass, including production. A single stage ends after its checks.
- A repository marked `rebuild_on_merge: true` starts that run on merge. Every flag may be false. Then only **Run workflow** starts a release.
- Python tests, TypeScript tests, Docker deploy, virtual-machine deploy, and Kubernetes deploy are in the step pool.
- A failed check restores that stage. Later stages in that run stay unstarted. The database stays.
- The job tells Slack or Teams. The server login key and the kubeconfig stay on the deploy computer.
- The review step is off.

## Extension points

- **Image retention.** A future policy could keep the latest 10 versions of each program image plus every version still needed for deployment or rollback. There is no cleanup in v1.
- **Linked pull requests across repositories (to explore).** How should Pravah link related PRs, check them together, and coordinate their merge order? Decide when to start a product build and what to do if one PR merges but another cannot. Do not assume GitHub can merge the set atomically. For now, each merge publishes independently.
- Run the review step first. It checks that the commit is on main and that the pull request has an approving review. On the free plan, editing the workflow can remove that step.
- Add a lock that editing the workflow cannot remove. Use the paid GitHub branch rule, or a small checker on your computer.
- Add a person who must approve a stage before it deploys. Version 1 has no approval wait. GitHub's [required reviewers](https://docs.github.com/en/actions/reference/workflows-and-actions/deployments-and-environments#required-reviewers) for private repositories require Enterprise. Later work can record approval and continue in a new run. See [asynchronous manual approval](low-level-design.md#v2-priority-asynchronous-manual-approval).
- Let Grafana, Prometheus Alertmanager, Datadog, PagerDuty, or Uptime Kuma start the same rollback.
- Add implementations when you add a language or another kind of host.

## Task plan

Do these in order. Check the result before the next one.

1. Create `pravah-pipeline` with the workflow generator, the stage rules, Deploy, and Check. Call Test, Publish, and Build image through reusable workflows.
2. Create `pravah-products`. Add `products/billing.yml` for alpha, beta, gamma, and production. Generate `.github/workflows/billing.yml` and commit it with the product file. Merging that change does not deploy.
3. Install the build and deployment runners on the company computer. Configure private GHCR access for the release workflow and deployment targets.
4. Add the publish workflow to one Python repository and one TypeScript repository. Merge to main. Confirm a version exists. Leave every `rebuild_on_merge` flag false, so production stays unchanged.
5. Start `billing.yml` with **Run workflow**. Confirm the private images are in GHCR. Confirm alpha, beta, gamma, and production are running that release, and each stage file records it only after that stage's checks pass.
6. Fail a production check. Confirm production returns to the release that was running before the attempt. Confirm beta and gamma stay on the release they already recorded, and the database is unchanged.
7. Mark one repository `rebuild_on_merge`, merge a change, and confirm a new run walks every stage. Merge a repository that is not marked, and confirm no product run starts.

## Current decisions

Use these choices with the low-level design. The low-level design is the deployment plan. When new information conflicts with either document, identify the affected behavior and discuss it before changing the decision. The low-level design explains [image identity](low-level-design.md#why-deploy-by-digest), [promotion](low-level-design.md#promote-without-rebuilding), and [rollback history](low-level-design.md#why-the-previous-git-commit-is-not-the-rollback-target).

- **A repository rebuilds a product only when that product file says `rebuild_on_merge: true`.** One flag is the whole rule. The application repository is marked true in the file. A library left false, and without `pin`, is picked up on the next build. A second "primary" switch would let the flag and the switch disagree.
- **`pin` is a full commit id, not a tag name.** The build accepts it only when the tag `sha-` plus that commit id points at that commit, so the commit was published. A tag name can be moved. A commit id cannot. `pin` together with `rebuild_on_merge: true` is rejected. Editing `pin` leaves the stages unchanged. A person starts the generated product workflow with **Run workflow** after the edit. A product-file edit also leaves the stages unchanged, so a check change cannot ship a release.
- **`image` changes only after deploy and checks pass.** Until then it remains the last good release, and the attempt is kept beside it. Recording the new digest first would make a failed check look like the current release.
- **Recovery and rollback are different operations.** A failed attempt puts back what was running at the start of the attempt, including every program. A person asking to roll back puts back `previous_image`. The initial release keeps one previous release, not a longer history.
- **A restored or broken stage does not promote onward.** The next successful deploy is what opens the following stage again.
- **The image is built from a Dockerfile.** Python and TypeScript differ in the Test step. They do not need two image-build implementations. A virtual machine runs that same image in a container, so rollback has one artifact everywhere.
- **A version is the git tag `sha-` plus the full commit id.** The tag never moves. A human semver policy is a later Publish implementation.
- **Private images live in GHCR.** Keep every image version in v1. The stage record still points to just the current and previous releases. Retaining the bytes does not add more rollback steps.
- **One generated workflow deploys every stage.** The generator writes `.github/workflows/<product>.yml` from the product file before anyone runs it. The first stage job needs the assemble job. Each later job needs the previous stage. The next job accepts the release only when the predecessor record is `ok` for the same release and operation. Private repositories on the free plan have no required reviewers, so version 1 does not wait for a person. A person approves a stage in later work.
- **Deploy credentials stay out of repositories and workflows.** The GitHub App signing key, kubeconfig, server login keys, and chat webhook stay on the company computer, isolated from application builds. Only the deployment runner may deploy. Targets have read-only access to private images.
- **Each stage record is `deployments/<product>/<stage>.yml` on the `deployments` branch.** The product file on `main` holds configuration only. The stage job writes its own file. Jobs that change one stage share the concurrency group `pravah:<product>:<stage>`, with `queue: max` and `cancel-in-progress: false`. Alpha and production for the same product can run at the same time. Git revision checks protect two pushes to `deployments`. There is no local lock.
- **Implementation lives in `pravah-pipeline` and `pravah-products`.**
- **A product sets the inputs that vary.** Health address, expected status, retry interval, published ports, and timeouts live in that product's files, per program where the programs differ. The platform does not keep one company-wide value for those.
- **Where more than one way exists, the product picks a named implementation or supplies the missing one.** The platform ships the common names. HTTP health is the first check. Docker is the first deploy. When those names do not fit, the product can point at a command in its own repository. The platform runs that command. The stage rules still decide whether the release stays.
- **GitHub Actions remains the workflow engine.** A workflow, a job, a step, and a reusable action are GitHub's. Pravah does not replace checkout, language setup, or image build. Those steps use `actions/checkout`, `actions/setup-python`, `actions/setup-node`, and `docker/build-push-action`. Shared workflows use `workflow_call`. Each stage job uses the concurrency group `pravah:<product>:<stage>`. Pravah decides which release is allowed, records it, and recovers a stage. The product file names the deploy and the checks. `product_file.load` parses those names once. The product file is the only list of those names.
