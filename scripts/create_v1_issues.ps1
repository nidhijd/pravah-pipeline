# Creates V1 tracking issues on nidhijd/pravah-pipeline. Requires: gh auth login
$ErrorActionPreference = "Stop"
$repo = "nidhijd/pravah-pipeline"

if (-not (Get-Command gh -ErrorAction SilentlyContinue)) {
  throw "gh is not on PATH. Install GitHub CLI and run: gh auth login"
}

gh auth status 2>&1 | Out-Null
if ($LASTEXITCODE -ne 0) {
  throw "gh is not authenticated. Run: gh auth login"
}

$issues = @(
  @{
    Title = "V1: CI validation for product configuration and generated workflows"
    Body  = @"
Maintainers can change product definitions and generated release workflows in the products repository without an automated gate that proves those changes are internally consistent and match what the pipeline would generate. That allows broken or drifted configuration to reach main, where it only fails during a real release or blocks dispatch.

End state: A dedicated validation path runs on changes to company and product configuration (and derived workflows) and rejects the change unless definitions are valid and committed workflows match the generator output for the pinned pipeline revision. Validation never performs deployment or needs deployment credentials.
"@
  }
  @{
    Title = "V1: Operator-initiated rollback for a single stage"
    Body  = @"
When a deployment succeeds but operators need to return one stage to the previous successful release, the platform can model rollback in principle, but there is no supported operator entry point in the products repository comparable to a normal release workflow. Operators cannot execute a documented, audited rollback without ad hoc steps.

End state: An operator can start a rollback for one product and one stage, supplying the release identity the stage is expected to be running, and the system either restores the previous successful release on that stage only or refuses without changing state. Repeated invocation with the same intent does not undo a completed rollback.
"@
  }
  @{
    Title = "V1: Alerts when application publish tests fail"
    Body  = @"
A failed test on merge to an application repository main branch stops tagging and publication but does not surface that failure through the same notification channel used for deployment failures. Teams may discover broken main only from the Actions UI, not from the operational channel they monitor for releases.

End state: When the publish workflow test job fails on main, stakeholders receive a failure notification that identifies the repository and run, without treating a failed test as a successful publication.
"@
  }
  @{
    Title = "V1: Deploy releases to VM-style targets"
    Body  = @"
Version 1 is defined to support deploying the same container images to environments that are not plain Docker on a single host. Today only the Docker deployment path is usable in product configuration; VM-style stages cannot be declared and executed through the normal release pipeline.

End state: A product stage can target a VM-style environment, deploy the assembled release there, run configured checks, and record outcomes with the same stage semantics (promotion, recovery, rollback) as Docker stages.
"@
  }
  @{
    Title = "V1: Deploy releases to Kubernetes"
    Body  = @"
Version 1 is defined to include Kubernetes as a deployment target using the same images built for other targets. Kubernetes stages cannot be configured and exercised end-to-end through the product release workflow, so products cannot progress through Kubernetes stages in one Actions run.

End state: A product stage can target a Kubernetes context and namespace, roll out the release, satisfy readiness and checks, and participate in multi-stage promotion and stage records like other targets.
"@
  }
  @{
    Title = "V1: Wait and metric deployment checks"
    Body  = @"
Stages are specified with more than HTTP health and command checks; products need timed waits and metric thresholds as first-class check types. Those check types cannot be declared in product configuration or enforced during a stage, so acceptance scenarios that depend on them cannot be represented.

End state: Wait and metric checks can be configured per stage, run within the stage timeout, and cause the stage to fail or pass on their own merits, with failure triggering the same recovery and notification behavior as other check failures.
"@
  }
  @{
    Title = "V1: Ordering safety when multiple releases overlap"
    Body  = @"
When several product releases overlap in time, stage work is serialized per stage but not ordered by when inputs were frozen. An older run can finish after a newer one and deploy an earlier combination of repository commits, undoing the effect of a later merge on another repository in the same product.

End state: The platform prevents a release that was frozen and queued earlier from deploying or promoting after a newer release for the same product has already advanced the authoritative deployment state, so production does not regress repository inputs without an explicit rollback.
"@
  }
  @{
    Title = "V1: Production-ready runner and registry access"
    Body  = @"
Deployments depend on a self-hosted runner and on pulling private images after build-time credentials are gone. Without documented, tested pull access and basic post-release verification, releases can succeed in Actions yet fail to restart containers or roll back later when the registry or runner is misconfigured.

End state: Operators have a documented setup where the deployment runner can always pull images required for deploy and recovery, and a minimal smoke path confirms a completed release is reachable on expected endpoints.
"@
  }
  @{
    Title = "V1: Policy for pipeline version pins across products and router"
    Body  = @"
Each product pins a pipeline revision, while the publication router also depends on a compatible pipeline version. The rules for when pins must move together versus independently are implicit, which causes friction when fixing one product or upgrading the router without accidental skew.

End state: A clear, written policy states how pipeline revisions are chosen and updated for products and for routing, and the repository setup matches that policy so upgrades are predictable.
"@
  }
  @{
    Title = "V1: Demonstrate LLD acceptance scenarios on the live demo"
    Body  = @"
Unit tests do not prove that the full Pravah demo and products repository satisfy the version-one acceptance scenarios in the low-level design (multi-stage promotion, rollback, recovery, notifications, overlapping runs, and registry access). Gaps remain between implemented in code and shown on the live system.

End state: Each remaining acceptance scenario is either demonstrated on the demo stack with a recorded pass or tracked as an explicit open gap with no ambiguity about v1 readiness.
"@
  }
)

$n = 0
foreach ($item in $issues) {
  $n++
  Write-Host "Creating $n/$($issues.Count): $($item.Title)"
  gh issue create --repo $repo --title $item.Title --body $item.Body
  if ($LASTEXITCODE -ne 0) {
    throw "gh issue create failed for: $($item.Title)"
  }
  Start-Sleep -Seconds 1
}

Write-Host "Done. Created $($issues.Count) issues on $repo."