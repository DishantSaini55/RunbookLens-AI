# INC-2041: Order API Outage After Cache Flush

Synthetic sample document. Severity: SEV1. Date: 14 February 2025. Duration: 95 minutes.

## Summary

The order API returned 503 errors to all customers from 09:12 to 10:47 CET. During the recovery of a
small network fault, an engineer followed the 2023 recovery procedure and ran `FLUSHALL` on Redis.

## Impact

About 6200 orders were delayed. No order was lost.

## Root cause

The empty cache sent all price lookups to `orders-db`. The database reached its limit of 300
connections, readiness probes failed, and the gateway had no healthy upstream (flag `UH`).

## Resolution

1. Traffic was limited to 200 requests per second per client.
2. The cache was filled by the job `price-warmup`, which took 25 minutes.
3. Traffic was restored in steps.

## Follow-up actions

- Remove `FLUSHALL` from the recovery procedure. Done in version 3.0.
- Run `price-warmup` automatically when the hit rate falls below 50 percent. Owner: Platform
  Engineering.
