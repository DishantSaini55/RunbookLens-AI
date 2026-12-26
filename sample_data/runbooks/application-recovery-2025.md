# Application Recovery Procedure (2025)

Synthetic sample document. Version 3.0, last review: June 2025.
Owner: Site Reliability Engineering. Applies to the order platform.
This version replaces the procedure from 2023.

## Recovery targets

The recovery time objective (RTO) for the order platform is 60 minutes. The recovery point objective
(RPO) is 5 minutes.

## Recovery steps

1. Declare a SEV1 incident. The incident commander leads the recovery.
2. Promote the `orders-db` standby in Gdansk with `patronictl failover`. Restore from a backup only
   if the standby is damaged.
3. Start the services in this order: `redis-cache`, `auth-service`, `order-api`, `billing-worker`,
   `web-frontend`.
4. Do not run `FLUSHALL` on Redis. A cold cache caused a second outage in INC-2041. Expire only the
   keys with the prefix `price:`.
5. Move traffic back in steps of 10, 50 and 100 percent, with 5 minutes between the steps.

## Verification

1. Run the smoke test suite `recovery-smoke`. All 24 checks must pass.
2. The 5xx rate must stay below 0.5 percent for 15 minutes after the last traffic step.

## Communication

Update the public status page every 30 minutes until the incident is closed.
