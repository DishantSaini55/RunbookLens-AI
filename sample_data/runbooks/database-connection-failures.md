# Database Connection Failures

Synthetic sample document. Applies to the PostgreSQL 15 clusters `orders-db` and `billing-db`.
Owner: Data Platform team.

## Symptoms

- Applications log `FATAL: remaining connection slots are reserved` or error code DB-1001.
- Requests that need the database time out after 30 seconds.
- The Grafana panel "DB Connections" shows more than 90 percent of `max_connections` in use.

## Common causes

1. Connection pool exhaustion: a service opens more connections than PgBouncer allows.
2. Long-running transactions that hold connections in the state `idle in transaction`.
3. Wrong credentials after a password rotation. The log then shows DB-1002.
4. The database host is unreachable because of a security group change. The log shows DB-1003.

## Diagnose pool exhaustion

1. Connect to the primary with the read-only role `dba_readonly`.
2. Count the connections by state:

   ```sql
   SELECT state, count(*) FROM pg_stat_activity GROUP BY state;
   ```

3. If more than 40 sessions are `idle in transaction`, find the owner in the column
   `application_name`.
4. Check the PgBouncer pool with `SHOW POOLS;`. A value of `cl_waiting` above 0 for more than
   one minute confirms pool exhaustion.

## Resolve pool exhaustion

1. Ask the owning team to restart the service that leaks connections.
2. If the service cannot be restarted, terminate sessions that have been `idle in transaction`
   for more than 10 minutes with `pg_terminate_backend(pid)`. This needs approval from the
   on-call database administrator.
3. Raise the PgBouncer `default_pool_size` from 25 to at most 50. Higher values overload the
   primary, which has `max_connections` set to 300.
4. Confirm that `cl_waiting` is back to 0 and that the error rate falls below 1 percent.

## Fix failed logins after a password rotation

1. Compare the secret version in Vault with the version the pod has mounted.
2. Restart the deployment so that it reads the new secret. Pods do not reload secrets on their
   own.
3. If logins still fail, check that the role is not locked. Five failed logins lock a role for
   15 minutes.

## Escalation

Page the on-call database administrator when connections stay above 90 percent for 10 minutes,
or at once when both clusters are affected.
