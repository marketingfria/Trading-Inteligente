# Off-site Storage Provider Evaluation

**Evaluation date:** 2026-12-07  
**Project state:** PAPER only; no provider connected and no production backup transfer enabled.

## Decision

Prefer **Cloudflare R2 Standard** as the first provider to integrate, subject to account setup, a cost/region review, and an isolated end-to-end restore test. Keep the existing provider-neutral `BackupStorageAdapter` contract so Backblaze B2 or another S3-compatible provider remains possible.

This is a technical preference, not a claim that an external backup is already operational.

## Comparison

| Provider | Published free allowance / pricing | API fit | Assessment |
|---|---|---|---|
| Cloudflare R2 Standard | 10 GB-month storage, 1 million Class A operations/month, 10 million Class B operations/month; internet egress free. Standard storage beyond allowance is published at $0.015/GB-month. | S3-compatible API. | Best initial fit for a small encrypted backup archive with occasional restore downloads. |
| Backblaze B2 | First 10 GB storage free; published pricing starts at $6.95/TB/month; egress free up to 3x average monthly stored data, then published overage applies. | S3-compatible API and native B2 API. | Strong alternative if storage grows beyond R2's free allowance or B2's economics fit better. |
| AWS S3 | New-customer free usage/credits depend on the current account plan and eligibility; AWS documents up to $200 credits for qualifying new customers, with plan and expiry conditions. | Native S3 API. | Technically mature, but free allowance is less predictable for a long-lived no-cost target. |
| Wasabi | Pay-as-you-go has a 1 TB monthly minimum and 90-day minimum storage duration under the published model. | S3-compatible API. | Not suitable for this project's small-volume free/low-cost requirement. |

Provider terms and prices can change. Recheck official pricing before enabling billing or production use.

## R2 integration constraints

1. Use R2 **Standard** storage for the initial integration; the free allowance does not apply to Infrequent Access.
2. Use the S3-compatible endpoint and a bucket-scoped API token with only the permissions required for the dedicated backup bucket.
3. Store credentials only in the deployment secret manager/environment, never in Git, the image, logs, source code, or this repository.
4. Keep the age encryption boundary: only `*.tar.age` leaves the host. Never upload plaintext TAR files, SQL dumps, SQLite files, or the age private identity.
5. Preserve create-only object semantics. R2 documents support for conditional `PutObject` with `If-None-Match`; the adapter must verify provider behavior and must never overwrite an existing object.
6. Keep read-after-write verification using downloaded byte count and SHA-256. Do not treat ETag as SHA-256.
7. Do not enable automatic deletion/retention yet. First implement listing/report-only behavior, then validate restore from an actual remote object in an isolated environment.
8. Track total retained encrypted bytes and monthly operations. The 10 GB-month free allowance is not an unlimited archive; old backups and versions count toward storage use.
9. Configure billing alerts/usage monitoring before connecting a paid account. Do not assume a hard spending cap exists unless verified in the provider account.

## Required gates before real integration

- User selects/creates the provider account and confirms the intended billing arrangement.
- Dedicated bucket and least-privilege token are configured outside the repository.
- Adapter integration tests cover create-only upload, timeout ambiguity, object collision, download, byte count, SHA-256 mismatch, transient errors, and credential failures.
- A real encrypted test backup is uploaded, downloaded, decrypted only in an isolated recovery location, and restored successfully.
- Document region, backup frequency, retention, RPO/RTO, alerting, and recovery ownership.
- Only after these gates may off-site upload be enabled on a real host. This does not authorize real trading.

## Official references checked

- Cloudflare R2 pricing: https://developers.cloudflare.com/r2/pricing/
- Cloudflare R2 S3 setup and credentials: https://developers.cloudflare.com/r2/get-started/s3/
- Cloudflare R2 S3 API compatibility and conditional operations: https://developers.cloudflare.com/r2/api/s3/api/
- Backblaze B2 pricing: https://www.backblaze.com/cloud-storage/pricing
- Backblaze B2 S3-compatible API: https://www.backblaze.com/docs/cloud-storage-about-backblaze-b2-cloud-storage
- AWS S3 pricing and Free Tier: https://aws.amazon.com/s3/pricing/
- Wasabi Pay-as-you-go pricing and minimums: https://wasabi.com/pricing/faq
