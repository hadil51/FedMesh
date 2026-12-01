# Security

FedMesh was built in an AWS Academy learner account. It is a proof of concept, not a hardened deployment.

Report a vulnerability in this repository privately to the repository owner. Do not open a public issue that includes account identifiers, state files, or credentials.

Known exposure in the current source, which should be removed or parameterized before a public push:

- `terraform/fl.tf` stores the SNS subscription address in `local.email`.
- `orchestrateur/fl_state_machine.asl.json` and `terraform/fl_state_machine_tf.asl.json` embed a concrete account id in Lambda and IAM role ARNs. `terraform/make_asl.py` copies that value when it rewrites the Phase 1 definition.

What the implementation actually does:

- Domain buckets created by Terraform have S3 Block Public Access enabled and SSE-S3 (`AES256`). The artifacts-bucket provisioner enables Block Public Access and does not call `put-bucket-encryption`.
- Queue listings show SSE-SQS. The Terraform queue resources do not set a customer managed key.
- Every Lambda, Glue job, crawler, and state machine uses the learner `LabRole`. There is no per-domain IAM boundary.
- SageMaker jobs in the same account read each domain's curated prefix. Bucket separation is a logical boundary, not a separate account or network boundary.
- The state machine definitions do not enable X-Ray.
- Terraform state is configured for an S3 backend and is gitignored. The backend block does not configure a DynamoDB lock.

Do not send Terraform state or the generated zip packages to an issue or a pull request.
