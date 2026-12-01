# Architecture

FedMesh trains one logistic-regression model across three domain datasets. Domain rows stay in domain buckets. The central workflow moves model parameters, row counts, and metrics.

Phase 2 is the same platform declared in Terraform, plus an event-driven ingestion path. It is not a second model architecture.

![Phase 1 architecture](architecture/phase1-architecture.png)

*Figure 1. Phase 1. Each domain owns raw and curated storage, a Glue catalog database, an Athena workgroup, and a local SageMaker training job. The central path aggregates weights and publishes the global model.*

![Phase 2 architecture](architecture/phase2-architecture.png)

*Figure 2. Phase 2. The data path is the same. A new object in a raw bucket starts a per-domain pipeline. Quarantine, alarms, and a dead-letter queue are added. Resource names carry `-tf` so the hand-built stack can remain.*

There is no SVG source for these architecture diagrams. These PNG diagrams are the architecture records.

## Domain boundary

A domain is one data owner: `informatique`, `gestion`, or `genie`. Each owner has its own raw, curated, and, in Phase 2, quarantine bucket, its own Glue database, and its own Athena workgroup.

The training job for a domain reads only that domain's curated prefix. It writes `local_weights.json` to the shared artifacts bucket. The file contains the weight vector, the bias, the training-row count, the test-row count, and the local evaluation. It does not contain student rows.

## What is centralized

Centralization is the orchestration and the parameter store, not a central copy of the raw tables.

| Concern | Where it lives |
|---|---|
| Student files | Domain raw bucket, then domain curated Parquet |
| Rejected rows | Domain quarantine bucket (Phase 2) |
| Catalog metadata | One Glue database per domain |
| Data contract | DynamoDB item per data product |
| Local weights and global model | Shared artifacts bucket, under `local-weights/` and `global/` |
| Round loop | One Step Functions state machine |
| Metrics and run history | CloudWatch namespace `FedMesh`, DynamoDB runs table |

A principal with the learner `LabRole` can read every bucket. The isolation is logical. It is not a separate AWS account, a VPC boundary, or a cryptographic guarantee. Federated averaging in this repository does not implement differential privacy or secure aggregation.

## Training interaction

1. `initialiser` writes `global/round_0/global.json` with a zero weight vector and a zero bias.
2. A Map state starts three SageMaker training jobs, `MaxConcurrency` 3. Each job loads the previous global file, scores it on a local holdout, then continues gradient descent from those parameters.
3. `agreger` reads the three `model.tar.gz` archives, applies FedAvg, and writes `global/round_{n}/global.json`.
4. `evaluer` combines the per-domain metrics, weighted by test-set size, and writes CloudWatch metrics and a DynamoDB history item.
5. If the round is below `n_rounds`, the round counter increments and the Map state runs again. Otherwise `publier` copies the last global file to `global/final/global.json`, packages `models/round_{n}/model.tar.gz`, attempts a SageMaker Model Registry package, and publishes an SNS message.

The state machine passes a `global` input channel on every round, including round 1. Round 1 therefore reads `global/round_0/`, which is the zero model written by `initialiser`. `sagemaker/train.py` still has a fallback to zeros if that file is absent.

## Ingestion interaction (Phase 2)

1. `aws_s3_bucket_notification` turns on EventBridge for each raw bucket.
2. Rule `csv-depose-<domain>-tf` matches `Object Created` under the prefix `etudiants/`.
3. The event is delivered to queue `fichiers-<domain>-tf`. After three failed receives it moves to `dlq-<domain>-tf`.
4. Lambda `fedmesh-demarrer-<domain>-tf` starts state machine `pipeline-<domain>-tf`.
5. The pipeline runs Glue job `job_<domain>_etl_tf`, lists the quarantine prefix, and sends an SNS message if `KeyCount` is greater than zero. A task failure sends a different SNS message and ends in `Echec`.
6. On Glue `SUCCEEDED`, rule `glue-reussi-<domain>-tf` invokes Lambda `fedmesh-catalogue-<domain>-tf`, which starts crawler `crawler_<domain>_curated_tf`.

Terraform also uploads the three source CSVs into the raw buckets. That upload is an object creation, so a fresh apply starts the pipelines without a separate copy command.

## Provisioning boundary

Phase 1 resources were created in the console and by the helper scripts. Their names have no `-tf` suffix. Phase 2 resources are in the Terraform configuration, with `-tf` or `_tf` in the name. `terraform destroy` does not remove the Phase 1 resources.

Domain and artifact buckets are created with `terraform_data` local-exec calls to `aws s3api`, not with `aws_s3_bucket`. Destroy runs `aws s3 rb --force`. The rest of the stack uses ordinary AWS-provider resources.

See [Phase 1](PHASE1_IMPLEMENTATION.md) and [Phase 2](PHASE2_IMPLEMENTATION.md) for the resource-level record.
