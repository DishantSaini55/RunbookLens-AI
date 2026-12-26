# Cache and Queue Operations

Synthetic sample document. Covers Redis 7 (`redis-cache`) and RabbitMQ 3.12 (`events-mq`).
Owner: Platform Engineering.

## Redis memory is full

Error code CACHE-4001 or the message `OOM command not allowed when used memory > 'maxmemory'`.

1. Check the usage with `redis-cli INFO memory`. The limit is 8 GB.
2. Find large keys with `redis-cli --bigkeys`. Run this on the replica, not on the primary.
3. Confirm that the eviction policy is `allkeys-lru`. With `noeviction`, writes fail as soon as the
   memory is full.

## Low cache hit rate

A healthy hit rate is above 85 percent. A lower rate after a deployment usually means that the key
format changed. The database load rises at the same time, so watch the connections on `orders-db`.

## Queue backlog

The alert starts at 10000 messages in the queue `order-events`.

1. Check the consumers in the RabbitMQ management page. Zero consumers means that `billing-worker` is
   down.
2. Scale `billing-worker` to at most 8 replicas. More consumers cause lock contention in
   `billing-db`.
3. Messages that fail 5 times go to `order-events.dlq`. Inspect them before they are replayed. Never
   purge the dead letter queue without approval from the Billing team.

## RabbitMQ blocks publishers

RabbitMQ stops accepting messages when less than 2 GB of disk space is free. Free disk space first.
Publishers continue without a restart.
