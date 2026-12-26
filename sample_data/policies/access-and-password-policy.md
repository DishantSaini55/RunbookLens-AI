# Access and Password Policy

Synthetic sample document. Policy ID: POL-03. Valid from March 2025.

## Passwords

- User passwords have at least 14 characters. They do not expire unless there is a sign of misuse.
- Service account passwords are stored in Vault and rotated every 90 days.
- An account is locked for 30 minutes after 10 failed sign-in attempts.

## Multi-factor authentication

Multi-factor authentication is required for all employees. Hardware keys (FIDO2) are required for
administrators. SMS codes are not allowed.

## Privileged access

Production access is granted for a maximum of 8 hours through the tool `access-broker`. Each request
needs a ticket number and approval from a second person. Shared administrator accounts are not
allowed.

## Emergency access

Two break-glass accounts exist. Their credentials are sealed in the safe of the Security Operations
Center. Each use must be reported to the security team within 1 hour, and the password is changed
afterwards.

## Leavers

Access of employees who leave is removed on their last working day before 18:00.
