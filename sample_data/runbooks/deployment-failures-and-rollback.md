# Deployment Failures and Rollback

Synthetic sample document. Applies to all services deployed with Argo CD and Helm.
Owner: Platform Engineering.

## When to roll back

Roll back at once, without further analysis, when one of these is true within 30 minutes after a
release:

- The 5xx rate is above 2 percent for 5 minutes.
- The p95 latency is more than twice the value before the release.
- A health check of a tier 1 service fails.

## Roll back a release

1. Announce the rollback in the channel `#deployments`.
2. Turn off automatic sync in Argo CD, otherwise it deploys the broken version again.
3. List the revisions with `helm history <release> -n <namespace>`.
4. Roll back: `helm rollback <release> <revision> -n <namespace> --wait --timeout 5m`.
5. Confirm that the pods run the previous image tag.
6. Create a ticket with the label `failed-release` and turn automatic sync on again after the fix is
   merged.

## Database migrations

A Helm rollback does not revert database migrations. Migrations must be backward compatible with the
previous release. If a migration is not compatible, stop and call the on-call database administrator
before the rollback.

## Common failures

- `ImagePullBackOff` (DEP-3001): the image tag does not exist or the registry token has expired. The
  token is valid for 12 hours.
- `CrashLoopBackOff` (DEP-3002): read the log of the previous container with
  `kubectl logs <pod> --previous`. A missing environment variable is the most common reason.
- Helm reports `another operation is in progress` (DEP-3003): an earlier release was interrupted.
  Roll back to the last revision with the status `deployed`.

## Release windows

Tier 1 services are released from Monday to Thursday between 09:00 and 15:00 CET. Releases on Friday
need approval from the head of engineering.
