# Application Recovery Procedure (2023)

Synthetic sample document. Version 1.4, last review: November 2023.
Owner: Infrastructure Operations. Applies to the order platform.

## Recovery targets

The recovery time objective (RTO) for the order platform is 4 hours. The recovery point objective
(RPO) is 1 hour.

## Recovery steps

1. Open a bridge call and name a recovery lead.
2. Restore `orders-db` from the latest nightly backup in Rotterdam.
3. Start the services in this order: `auth-service`, `order-api`, `billing-worker`, `web-frontend`.
4. Clear the Redis cache completely with `redis-cli FLUSHALL` before traffic is allowed.
5. Switch the load balancer back by hand.

## Verification

Place one test order. When it is confirmed, open the platform to customers.

## Communication

Send a status mail to all customers every 60 minutes.
