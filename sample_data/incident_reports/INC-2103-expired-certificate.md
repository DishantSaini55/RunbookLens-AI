# INC-2103: Expired Certificate Blocked Sign-in

Synthetic sample document. Severity: SEV2. Date: 3 September 2025. Duration: 37 minutes.

## Summary

Employees could not sign in to internal applications from 07:58 to 08:35 CET. The browser showed
`NET::ERR_CERT_DATE_INVALID` for `sso.halvorsen.example`.

## Impact

About 850 employees were affected. Customer systems were not affected.

## Root cause

The TLS certificate of the identity provider expired at 07:58. The renewal by `cert-manager` had
failed for 21 days because the DNS validation token had been revoked. The alert was sent to a mailbox
that nobody reads.

## Resolution

1. A new certificate was issued by hand and installed on the ingress.
2. The DNS token was replaced and automatic renewal was tested.

## Follow-up actions

- Alert the on-call engineer 14 days before a certificate expires.
- Review all alerts that are sent to shared mailboxes.
