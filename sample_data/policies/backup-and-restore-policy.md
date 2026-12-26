# Backup and Restore Policy

Synthetic sample document. Policy ID: POL-07. Valid from January 2025.

## Backup schedule

| Data | Method | Frequency | Retention |
| --- | --- | --- | --- |
| `orders-db`, `billing-db` | Full backup | Daily at 02:00 CET | 35 days |
| `orders-db`, `billing-db` | WAL archive | Every 5 minutes | 7 days |
| File shares | Incremental | Every 6 hours | 30 days |
| Kubernetes resources | Velero snapshot | Daily at 04:00 CET | 14 days |

## Storage

Backups are encrypted with AES-256 and copied to the second data center within 2 hours. Backup
storage is immutable for 14 days, so that ransomware cannot delete it.

## Restore tests

Each tier 1 database is restored to an isolated environment every quarter. The result is recorded in
the ticket system. A restore test counts as failed when it takes longer than 90 minutes.

## Request a restore

Restores of production data need a ticket and approval from the data owner. File restores for
employees are done by the service desk within one working day.
