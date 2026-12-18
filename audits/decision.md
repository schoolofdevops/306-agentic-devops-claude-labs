Decision: no, not the nightly audit. A separate fix job proposes the change, and a person approves it.
Level: L3 Submit: the fix job opens a pull request that removes the bucket policy and turns on the public access block; a person reviews and merges it, and the pipeline applies it.
Identity: a separate fix role, not northstar-audit, allowed only s3:DeleteBucketPolicy and s3:PutPublicAccessBlock on northstar-exports, used by the pipeline after the merge.
Evidence: a record of reviewed fixes: every bucket fix it proposes for a month, each reviewed, with none wrong and none that broke a consumer of the bucket, before anyone discusses letting it apply without a review.
