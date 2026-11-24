# Security remediation tasks

Owner for the baseline exceptions: `@bakberdy`.

These tasks back the temporary entries in `security/exceptions.json`. An exception must be removed
when its task is completed and cannot be renewed without a new review of the reason and scope.

## Renewal review: 24 November 2026

The owner `@bakberdy` renewed the six configuration exceptions on 2026-11-24.

- Previous expiry: 2026-09-30. New expiry: 2027-03-31.
- Reasons and scope are unchanged: the Terraform and container-hardening work is outside the
  current local-platform work.
- `PYSEC-2026-1845` was removed, not renewed, because pytest is now 9.2.0.

## Container: non-root

Move the application runtime to a dedicated non-root user while preserving upload permissions and
container health. This is part of the container-hardening backlog. Target: 31 March 2027.

## Signed commits

Migrate contributors and automation to verified commit signing, then enable
`require_signed_commits` for protected `main` and remove `GIT-0004`. Target: 31 March 2027.

## State: KMS

Design and test migration of the adopted Terraform state bucket from SSE-S3 to a customer-managed
KMS key, including state recovery access. Target: 31 March 2027.

## Root volume encryption

Create a no-data-loss replacement procedure for the adopted development and production EC2 root
volumes, prove it in development, and then enable encrypted roots. Target: 31 March 2027.

## Restricted egress

Inventory required outbound destinations and replace unrestricted egress with VPC endpoints,
proxies, or explicit rules without breaking ECR, SSM, packages, DNS, and certificate renewal.
Target: 31 March 2027.

## Private subnet

Design the load balancer/NAT or endpoint topology needed to move application instances out of the
public subnet without losing HTTPS or SSM operations. Target: 31 March 2027.
