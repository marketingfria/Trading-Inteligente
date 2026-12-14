# Off-site Storage Provider Evaluation

**Evaluation date:** 2026-12-07  
**Project state:** PAPER only; no provider connected and no production backup transfer enabled.

## Decision

Prefer **Cloudflare R2 Standard** for the first provider adapter. Keep the provider-neutral `BackupStorageAdapter` contract so another S3-compatible provider remains possible. The R2 adapter is implemented as an isolated component with simulated tests only; it is not wired to the backup job and has no credentials.

## Pricing and fit

| Provider | Published free allowance / pricing | API fit | Assessment |
|---|---|---|---|
| Cloudflare R2 Standard | 10 GB-month storage, 1 million Class A operations/month, 10 million Class B operations/month; internet egress free. Standard storage beyond allowance is published at $0.015/GB-month. | S3-compatible API. | Best initial fit for a small encrypted archive with occasional restore downloads. |
| Backblaze B2 | First 10 GB storage free; published pricing starts at $6.95/TB/month; egress free up to 3x average monthly stored data, then published overage applies. | S3-compatible API and native B2 API. | Strong alternative if its economics fit better. |
| AWS S3 | New-customer free usage/credits depend on account plan and eligibility. | Native S3 API. | Mature, but free allowance is less predictable for a long-lived no-cost target. |
| Wasabi | Pay-as-you-go has a 1 TB monthly minimum and 90-day minimum storage duration under the published model. | S3-compatible API. | Not suitable for this project's small-volume free/low-cost requirement. |

Recheck provider prices, quotas, and account eligibility before enabling billing. The free R2 allowance is not unlimited; retained versions and old backups consume storage.

## R2 adapter implementation boundary

- `backend/app/services/backup_storage_r2.py` implements the provider adapter using an injected boto3 S3 client.
- `create_r2_s3_client()` accepts credentials at runtime and configures HTTPS endpoint, region `auto`, connect/read socket timeouts, and a single SDK attempt. It does not read or persist secrets.
- Upload uses atomic `If-None-Match: *` create-only semantics and rejects files larger than 5 GiB rather than silently switching to multipart.
- HTTP 412 is classified as an existing object; transient network/service errors are retryable; permission/configuration errors fail permanently.
- Download streams to a new local file and refuses to overwrite an existing destination.
- The generic uploader then downloads and compares byte count and SHA-256. ETag is not treated as SHA-256.
- The adapter has no list, delete, retention, decryption, or production wiring functionality.
- Tests use a fake S3 client for provider error/edge cases and a real installed botocore client with `Stubber` to validate the conditional `PutObject` request model and streaming `GetObject` path without network access. CI does not contact R2 and does not receive credentials.

The socket timeout bounds connection establishment and socket inactivity, not total wall-clock duration. This distinction is intentional and documented; do not describe it as a strict end-to-end deadline.

## Security and operational gates

1. Only encrypted `*.tar.age` files may leave the host. Never upload plaintext TAR, SQL dumps, SQLite files, or the age private identity.
2. Use a dedicated bucket and least-privilege token. Keep credentials in a secret manager/environment, never Git, Docker images, logs, or chat.
3. Keep create-only object semantics and read-after-write SHA-256 verification.
4. Do not enable automatic deletion or retention yet.
5. A real encrypted test backup must be uploaded, downloaded, decrypted only in an isolated recovery location, and restored successfully before off-site backup can be called operational.
6. Document region, frequency, retention, RPO/RTO, monitoring, and recovery ownership.
7. Billing alerts/usage monitoring must be configured before connecting a paid account.

## Official references

- R2 pricing: https://developers.cloudflare.com/r2/pricing/
- R2 S3 setup and boto3: https://developers.cloudflare.com/r2/examples/aws/boto3/
- R2 conditional operations: https://developers.cloudflare.com/r2/api/s3/conditional-operations/
- R2 S3 API compatibility: https://developers.cloudflare.com/r2/api/s3/api/
- Backblaze B2 pricing: https://www.backblaze.com/cloud-storage/pricing
- AWS S3 pricing: https://aws.amazon.com/s3/pricing/
- Wasabi pricing: https://wasabi.com/pricing/faq

## Current status

**Adapter code and simulated tests only. No R2 account, bucket, API token, remote object, production transfer, or restore from a real provider has been configured.**
