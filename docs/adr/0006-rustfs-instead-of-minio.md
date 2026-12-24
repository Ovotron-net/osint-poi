# RustFS instead of MinIO for S3-compatible object storage

The spec names MinIO as the evidence vault for self-hosted and air-gapped installs, but MinIO stopped publishing community container images: `minio/minio` no longer exists on Docker Hub and `quay.io/minio` requires authentication. We use RustFS (Apache-2.0, S3-compatible, pinned releases such as `rustfs/rustfs:1.1.0`) wherever MinIO was planned. The backend talks to it only through the standard S3 API (boto3), so AWS S3 remains a drop-in for cloud installs.

## Considered Options

- **Chainguard MinIO image**: free tier only offers a moving `latest` tag, so versions can't be pinned.
- **Build MinIO from its AGPL source**: workable, but we would own the image build and patching.
- **LocalStack locally, real S3 later**: leaves the self-hosted and air-gapped vault undecided.

## Consequences

- RustFS advertises S3 Object Lock (WORM). The evidence vault epic must verify Compliance-mode Object Lock and retention behaviour against RustFS before relying on it for TR-FOR-02.
