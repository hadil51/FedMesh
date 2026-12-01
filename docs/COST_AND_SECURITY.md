# Security, cost, and limitations

This is a learner-lab proof of concept. The sections below describe controls that are present in the Terraform, the Python, or a published screenshot. Anything else is listed as not implemented.

## Security posture

| Control | What is in place |
|---|---|
| Public access | Domain and artifact buckets created by the Phase 2 provisioners set all four S3 Block Public Access flags. The Phase 1 build notes specify the same console default. |
| Encryption at rest | Domain-bucket provisioners set SSE-S3 (`AES256`). The artifacts-bucket provisioner does not. The SQS console listing shows SSE-SQS on the six queues. No customer managed KMS key is defined. |
| IAM | Glue, Lambda, Step Functions, and SageMaker use `arn:aws:iam::<account>:role/LabRole`. There are no domain-scoped roles. |
| Data boundary | Separate buckets and prefixes. The same role can read all of them. Training jobs read curated objects in-account. |
| Transport of model updates | Plain JSON and `model.tar.gz` in S3. No secure aggregation. |
| Privacy mechanism | None. Holding raw rows in the domain bucket is an architectural choice, not differential privacy. |
| Workflow tracing | X-Ray is disabled on `fedmesh-plan-fl` and `pipeline-genie-tf` in the captured details pages. |
| SNS | `fedmesh-alertes-tf` allows `events.amazonaws.com` and `cloudwatch.amazonaws.com` to publish. The account statement uses `Principal: AWS "*"` with a `SourceOwner` condition equal to the caller account. That is not an anonymous publish grant, and it is also not a tightly scoped principal list. |
| Secrets | No Secrets Manager resource. The alert address is a Terraform local. The state machine JSON contains account-scoped ARNs. |
| State | S3 backend, no lock table, state files gitignored. |

## Cost

The expensive units are short-lived, and they start only when a pipeline or a training execution starts. The weekly rule is declared `DISABLED`, so it does not start training on its own. The captured EventBridge page shows the seven ingestion and Glue rules, not that weekly rule.

Observed compute from the published screenshots:

| Workload | Observation |
|---|---|
| SageMaker | `ml.m5.large`, one instance, 5 GB volume, max runtime 900 seconds. Completed jobs in both phases show a duration of about 2 minutes. A 3-round execution starts 9 jobs. |
| Phase 1 state machine | Execution `run1` succeeded in `00:08:06.992`. |
| Phase 2 state machine | `tf-run1` and `tf-run2` each succeeded in about `00:08:33`. |
| Glue | Glue 4.0, worker type `G.1X`, 4 workers, auto scaling enabled. The 7-day monitoring view shows 6 succeeded runs, 0 failed, and 1 DPU-hour. Individual runs are 1 or 2 minutes at 0.04 or 0.05 DPU-hours. |
| Athena | One Phase 1 grouped count scanned 4.10 KB and ran in 474 ms. The Phase 2 three-domain count completed with a reported run time of 863 ms. |
| DynamoDB | On-demand. The published scans report 2 RCUs. |
| Lambda, SQS, EventBridge, SNS, S3 | No separate cost figure was captured. Queues were empty in the listing. |

Leaving both phases deployed keeps the stored objects and the idle control-plane resources. It does not keep a training instance running after the job stops. Destroy is documented in [Deployment](DEPLOYMENT.md). Destroy does not remove Phase 1.

## Limitations

- One account, one role, one region.
- Synthetic students from `generate_data.py` (NumPy seed 42). This is not a study of real academic data.
- The model is L2-free logistic regression with full-batch gradient descent. It is the right size for the orchestration test. It is not an evaluation of a larger federated algorithm.
- Global accuracy on AWS is a size-weighted mean of per-domain holdout scores. There is no central holdout, because the rows are not gathered.
- Phase 1 Glue quality was built in the visual editor. Phase 2 enforces a Spark predicate in `terraform/etl.py`. The DynamoDB contract does not list every predicate the Spark job checks. `taux_devoirs_rendus` and `echecs_precedents` are checked in Spark and are not in the stored rule list.
- Bucket creation depends on local-exec provisioners. A failed CLI call is harder to reconcile than an `aws_s3_bucket` resource.
- The state machine JSON is not fully generated from Terraform. Account-specific ARNs are copied from the Phase 1 export.
- Model Registry registration is best-effort. The Lambda catches a registry error so the round can still finish. Captured packages stay in `PendingManualApproval`. There is no approval or deployment stage.
- No CI, no policy-as-code check, no multi-environment workspace, and no state lock.
- The artifacts bucket provisioner does not set default encryption, unlike the domain buckets.
