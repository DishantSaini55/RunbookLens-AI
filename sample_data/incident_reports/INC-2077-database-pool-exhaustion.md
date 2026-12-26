# INC-2077: Connection Pool Exhaustion in Billing

Synthetic sample document. Severity: SEV2. Date: 22 May 2025. Duration: 48 minutes.

## Summary

Invoices could not be created from 14:05 to 14:53 CET. `billing-worker` logged DB-1001 and PgBouncer
showed 180 waiting clients.

## Impact

1140 invoices were created late. Customers could still place orders.

## Root cause

Release 4.18.0 of `billing-worker` did not close transactions when the tax service timed out. The
sessions stayed `idle in transaction` until the pool was exhausted.

## Resolution

1. The on-call database administrator terminated 96 idle sessions.
2. `billing-worker` was rolled back to release 4.17.2.
3. The parameter `idle_in_transaction_session_timeout` was set to 5 minutes on `billing-db`.

## Follow-up actions

- Add an alert when `cl_waiting` is above 0 for one minute.
- Add an integration test that simulates a timeout of the tax service.
