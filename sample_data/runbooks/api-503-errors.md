# API 503 Service Unavailable

Synthetic sample document. Applies to all services behind the Envoy gateway.
Owner: Platform Engineering.

## What a 503 means here

The gateway returns 503 when it has no healthy upstream. The response flag in the access log tells
which case applies:

- `UH`: no healthy upstream host. All pods failed their readiness probe.
- `UF`: the connection to the upstream failed.
- `UO`: the circuit breaker is open because of too many pending requests.

A 503 is not the same as a 504. A 504 means that the upstream accepted the request but did not
answer within the 15 second gateway timeout.

## First response

1. Read the response flag in the gateway log.
2. Check the pods: `kubectl get pods -n <namespace> -l app=<service>`.
3. Check whether a deployment finished in the last 30 minutes. If so, follow the rollback steps in
   the deployment runbook first.
4. Check the dependencies of the service in the service inventory. A failing database or cache is
   the most frequent root cause.

## No healthy upstream (UH)

1. Run `kubectl describe pod <pod>` and read the readiness probe events.
2. If the pods were killed with reason `OOMKilled`, raise the memory limit by 25 percent and
   restart the deployment.
3. If the probe fails because a dependency is down, repair the dependency. Do not remove the
   readiness probe.

## Circuit breaker open (UO)

1. Compare the request rate with the normal rate on the "Gateway Overview" dashboard.
2. Scale the service to at most 12 replicas: `kubectl scale deployment <service> --replicas=12`.
3. The breaker opens at 1024 pending requests and closes by itself after 30 seconds without new
   failures.
4. If traffic is abnormal, enable the rate limit of 200 requests per second per client.

## Verify recovery

The incident is over when the 5xx rate stays below 0.5 percent for 15 minutes and all pods are
`Ready`.
