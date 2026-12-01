![FedMesh — Federated learning on a Data Mesh](docs/images/overview/fedmesh-banner.png)

# FedMesh

Federated learning platform on AWS, with a domain-oriented data mesh and Terraform-based infrastructure automation.

![AWS](https://img.shields.io/badge/AWS-us--east--1-232F3E?logo=amazonwebservices&logoColor=white)
![Terraform](https://img.shields.io/badge/Terraform-%3E%3D1.5-844FBA?logo=terraform&logoColor=white)
![Python](https://img.shields.io/badge/Python-3.12%20Lambda-3776AB?logo=python&logoColor=white)

[Architecture](docs/ARCHITECTURE.md) · [Phase 1](docs/PHASE1_IMPLEMENTATION.md) · [Phase 2](docs/PHASE2_IMPLEMENTATION.md) · [Validation](docs/VALIDATION.md) · [Deployment](docs/DEPLOYMENT.md) · [Security and cost](docs/COST_AND_SECURITY.md)

## Executive summary

FedMesh trains one logistic-regression model for the binary target `echec` (student failure) across three domain datasets. Each domain keeps its rows in its own S3 buckets. SageMaker training jobs read only the curated prefix of their domain and write weights, a bias, a row count, and local metrics. A Step Functions state machine averages those parameters with FedAvg and writes the next global model back to a shared artifacts bucket.

The data products are synthetic and reproducible (`generate_data.py`, NumPy seed 42): 600 computer-science rows (`informatique`), 450 management rows (`gestion`), and 300 engineering rows (`genie`). The schema is shared. The generating distributions are not.

Phase 1 was built in the console and with helper scripts, then executed. Phase 2 is that platform declared in Terraform, with a different name suffix (`-tf`), plus an event-driven ingestion path, a quarantine check, a dead-letter queue, and alarms. Both stacks can exist in the same account. `terraform destroy` removes only the Terraform stack.

The implementation runs in one AWS Academy account, in `us-east-1`, under the shared learner role `LabRole`. It is a proof of concept. It does not implement differential privacy, secure aggregation, or per-domain IAM.

## Architecture

![Phase 1 architecture](docs/architecture/phase1-architecture.png)

*Phase 1. Domain storage and local training, with a central parameter exchange. No quarantine bucket and no event-driven ingestion.*

![Phase 2 architecture](docs/architecture/phase2-architecture.png)

*Phase 2. The same training loop, declared in Terraform. Object creation starts a per-domain pipeline. Quarantine, alarms, and a dead-letter queue are new.*

Component interaction, including what is centralized and what stays in the domain, is in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md). There is no SVG source in the repository.

## Design principles

| Principle | In this repository |
|---|---|
| Domain ownership of rows | Implemented. One raw bucket, one curated bucket, one Glue database, and one Athena workgroup per domain. Phase 2 adds a quarantine bucket. |
| Central exchange of parameters only | Implemented. `agreger` reads JSON weights from training archives. It does not read student tables. |
| Same training code locally and on SageMaker | Implemented. `fl_local/fl_core.py` is imported by the local simulation and packaged into the training source directory. |
| Contract before consumption | Implemented as a DynamoDB item per product, plus a Glue job that filters rows. The stored rules and the Spark predicate are related and not identical. See [Phase 2](docs/PHASE2_IMPLEMENTATION.md). |
| Reproducible infrastructure | Implemented for the `-tf` stack. Phase 1 remains a console build. Bucket creation uses CLI provisioners rather than `aws_s3_bucket`. |
| Isolation between domains | Logical only. A principal with `LabRole` can read every bucket. |
| Privacy of the training records | Not implemented. No differential privacy and no secure aggregation. |
| Production operation | Not this repository. Single account, no state lock, no CI, no approval workflow beyond `PendingManualApproval`. |

## Technology stack

Only services that the code or the captured console state actually uses.

| Area | Service | Role |
|---|---|---|
| Object storage | Amazon S3 | Raw, curated, and quarantine data. Artifacts, global models, Terraform state. |
| Catalog and ETL | AWS Glue | One database per domain, visual jobs in Phase 1, Spark jobs in Phase 2, crawlers on curated Parquet. |
| Query | Amazon Athena | Per-domain workgroups, engine version 3. |
| Contract and history | Amazon DynamoDB | On-demand contract table and run-history table. |
| Training | Amazon SageMaker | `ml.m5.large` training jobs, scikit-learn 1.2 image, Model Registry group `fedmesh-risque-echec`. |
| Orchestration | AWS Step Functions | Standard workflow for the round loop. Phase 2 adds one pipeline workflow per domain. |
| Compute | AWS Lambda | Python 3.12. Init, aggregate, evaluate, publish. Phase 2 also starts pipelines and crawlers. |
| Ingestion | Amazon EventBridge, Amazon SQS | Phase 2. Object-created rules, a queue, and a dead-letter queue per domain. |
| Notification | Amazon SNS | Model publication. Phase 2 adds `fedmesh-alertes-tf`. |
| Metrics | Amazon CloudWatch | Namespace `FedMesh`, two dashboards, DLQ and execution-failure alarms in Phase 2. |
| Provisioning | Terraform | AWS provider 5.100.0, archive provider 2.8.1. Phase 2 only. |
| Model code | Python, NumPy | Logistic regression and FedAvg. pandas reads the local CSVs. |

## Data architecture

Each CSV has the same columns: `id`, `taux_presence`, `moyenne`, `heures_etude_semaine`, `taux_devoirs_rendus`, `echecs_precedents`, `travaille_temps_partiel`, `echec`. Identifiers are `INF`, `GES`, or `GEN` plus four digits.

| Domain | Rows | Grade profile | Attendance profile | Product id |
|---|---:|---|---|---|
| informatique | 600 | mean 12.5 | mean 0.82 | `etudiants_informatique` |
| gestion | 450 | mean 11.5 | mean 0.78 | `etudiants_gestion` |
| genie | 300 | mean 12.0 | mean 0.85 | `etudiants_genie` |

Curated storage is Parquet under `etudiants/`. Athena workgroups write results under that domain's `athena-results/` prefix. The Phase 2 curated count is 600 / 450 / 300, matching the generator.

![Athena counts](docs/images/phase2/data-validation/athena-counts.png)

*Phase 2 curated tables, workgroup `wg_informatique_tf`.*

Phase 2 Spark rules in `terraform/etl.py` reject a row when an id is missing or duplicated, when `taux_presence` or `taux_devoirs_rendus` is outside `[0, 1]`, when `moyenne` is outside `[0, 20]`, when `echec` is not 0 or 1, or when `echecs_precedents` is negative. Good rows overwrite the curated prefix. The quarantine prefix is rewritten only if at least one row fails. The DynamoDB contract records a shorter rule list: `id`, `taux_presence`, `moyenne`, and `echec`.

## Federated learning

`fl_local/fl_core.py` standardizes the six features with fixed scales `[1, 20, 40, 1, 5, 1]` so that a weight is comparable across domains. Parameters start at zero. `train_local` runs full-batch gradient descent (default 50 epochs, learning rate 0.5). The loss is the mean binary cross-entropy. `evaluate` reports that loss and the accuracy at probability 0.5.

Aggregation uses the training-row count, which is 80 percent of each file after the split:

```text
N = n_informatique + n_gestion + n_genie
w = Σ (n_i / N) * w_i
b = Σ (n_i / N) * b_i
```

The local simulation splits each file 80/20 with NumPy seed 0 and prints ten rounds. SageMaker uses the same functions. Each job receives `SM_CHANNEL_TRAIN` and, on every round including round 1, `SM_CHANNEL_GLOBAL`. Round 1 reads `global/round_0/global.json`, which `initialiser` writes as zeros. `train.py` falls back to zeros only if that object is missing.

On AWS, `evaluer` does not see the rows. It averages the accuracy and loss that each job reported for the model it received, weighted by `n_test`, and it also averages local accuracy the same way. Those figures are written to CloudWatch and to the runs table.

A 10-round local run ends at informatique 0.775, gestion 0.833, genie 0.733, global 0.785. The full table is in [Validation](docs/VALIDATION.md).

![Local simulation](docs/images/overview/local-simulation.png)

*Rendered output of `python fl_local/simulate_local.py data`. This is not an AWS screenshot.*

## Phase 1 and Phase 2

Phase 1 proved the loop: visual Glue jobs, console resources, four Lambdas, one state machine, one publication topic, and one dashboard. The succeeded execution `run1` took `00:08:06.992`. Execution `run3` (3 rounds, 50 epochs, learning rate 0.5) left nine `Completed` training jobs and a 189-byte `global/final/global.json`.

Phase 2 is the same loop, generated from `orchestrateur/fl_state_machine.asl.json` by `terraform/make_asl.py`, with a SageMaker retry for throttling and resource limits. Around that loop, Terraform adds the buckets, the Spark ETL, the crawlers, the workgroups, the contracts, the runs table, the queues, the rules, the alarms, and a disabled weekly schedule. Two succeeded executions, `tf-run1` and `tf-run2`, each took about 8 minutes 33 seconds. The final object from `tf-run2` is 185 bytes.

The walkthroughs, with the console evidence, are in [Phase 1](docs/PHASE1_IMPLEMENTATION.md) and [Phase 2](docs/PHASE2_IMPLEMENTATION.md).

## Decisions and trade-offs

| Decision | Rationale in this design | Trade-off |
|---|---|---|
| One bucket pair per domain | Rows never need a shared database. Training inputs stay addressable by prefix. | More buckets to inventory. `LabRole` still sees all of them. |
| Raw, curated, quarantine | Arrival, accepted training input, and rejected rows are different objects. | Phase 1 has no quarantine bucket. The two phases do not enforce quality the same way. |
| Glue catalog and Athena workgroups | Parquet is readable without a database server. Result location and query cost stay per domain. | The catalog is metadata. It is not an access boundary. |
| Step Functions for the round loop | The Map state, the round counter, and the failure path are explicit. | The ASL files embed account-specific ARNs. |
| Lambda for init, average, evaluate, publish | The steps are short and must not load student frames. | Aggregation latency is the time to pull three small archives. |
| SQS in front of the pipeline | Object-created bursts are buffered. A poison message lands in the DLQ after three receives. | Another moving part for a three-file dataset. |
| Phase 1 before Terraform | The loop was executed before it was encoded. | Two naming schemes (`482915` and `tf-482915`) coexist. |
| `terraform_data` and the AWS CLI for buckets | This is how the stack creates and destroys them. The file does not document an alternative. | Destroy runs `aws s3 rb --force`. Drift is outside the S3 resource schema. |
| Fixed feature scales and a linear model | Weights from different domains stay on one scale, and the round is cheap enough to run in a lab. | Not a study of a larger model class. |
| `PendingManualApproval` | A package is recorded without being promoted. | There is no deployment stage. Registry errors are caught so the round can still finish. |

## Validation

Measured results only. Charts are not reduced to invented axis values.

| Run | What was measured |
|---|---|
| Local, 10 rounds | Global accuracy moves from 0.685 to 0.785. Round 10 domain accuracies: 0.775, 0.833, 0.733. |
| Phase 1 `run1` | Succeeded in `00:08:06.992`. |
| Phase 1 `run3` | Nine training jobs `Completed` in about 2 minutes. Final object 189.0 B at 30 November 2026, 21:01 UTC+1. |
| Phase 1 history | Received-model accuracy on the visible `plateforme` rows: 0.5972, 0.5972, 0.6361. |
| Phase 2 Glue | 6 runs, 6 succeeded, 1 DPU-hour, 4 × `G.1X`. |
| Phase 2 `tf-run1`, `tf-run2` | Both succeeded, durations `00:08:33.335` and `00:08:33.973`. |
| Phase 2 history | Received-model accuracy 0.6259, 0.6407, 0.6889 across the three rounds. The same pairs were recorded on both executions. |
| Phase 2 final object | 185.0 B at 1 December 2026, 13:28:08 UTC+1. |
| Quarantine path | SNS subject `FedMesh : contrat non respecte (genie)`. The pipeline execution still ends in `Termine`. |

Model package versions 1 through 4 were observed in `PendingManualApproval`. The console listing is withheld because the ARNs contain the account id.

Details and figures: [docs/VALIDATION.md](docs/VALIDATION.md).

## Observability

Training and evaluation publish to CloudWatch namespace `FedMesh`. Dashboards `fedmesh-gouvernance` and `fedmesh-gouvernance-tf` show per-domain local accuracy and the global accuracy and loss. Each round also writes an item to the runs table.

![Phase 1 dashboard](docs/images/phase1/monitoring/dashboard.png)

![Phase 2 run history](docs/images/phase2/monitoring/runs-table.png)

Phase 2 alarms the dead-letter queues and `ExecutionsFailed` on the pipelines and on `fedmesh-plan-fl-tf`. Glue failure, timeout, and error events publish to `fedmesh-alertes-tf`. Missing alarm data is treated as not breaching.

Not covered: X-Ray (disabled on the captured state machines), Lambda and Glue log retention, a cost alarm, and any metric of privacy loss. The two dashboards share one namespace, so Phase 1 and Phase 2 metrics are not separated by a namespace.

## Repository layout

```text
FedMesh/
├── data/                         # synthetic CSVs used by the local simulation
├── etudiants/                    # the same CSVs, uploaded by Terraform
├── fl_local/
│   ├── fl_core.py                # logistic regression, evaluation, FedAvg
│   └── simulate_local.py
├── generate_data.py
├── governance/seed_contrats.py   # Phase 1 contract items
├── orchestrateur/
│   ├── lambda_function.py        # initialiser, agreger, evaluer, publier
│   └── fl_state_machine.asl.json
├── sagemaker/
│   ├── train.py
│   ├── launch_training.py        # Phase 1 single-job helper
│   ├── upload_code.py
│   └── requirements.txt          # pyarrow, installed in the training container
├── terraform/                    # Phase 2 stack and its provider lock
│   ├── etl.py
│   ├── ingestion.py
│   ├── make_asl.py
│   └── fl_state_machine_tf.asl.json
├── docs/
│   ├── architecture/             # the two PNG diagrams
│   └── images/                   # console evidence, grouped by phase
├── requirements.txt              # local simulation pins
├── CONTRIBUTING.md
└── SECURITY.md
```

`terraform/.terraform.lock.hcl` is part of the stack (AWS provider 5.100.0). A provider lock that had been created at the repository root, for AWS provider 6.74.0, was removed so it would not be mistaken for the stack lock. State files, `.terraform/`, and the generated zip archives are gitignored.

## Deployment

The operational sequence, including the required state bucket and the email local, is in [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md). Short form:

```bash
python fl_local/simulate_local.py data
cd terraform
terraform init
terraform validate
terraform plan
terraform apply
```

Change `local.email` before apply. Confirm the SNS subscriptions. Apply uploads the CSVs and that upload starts the domain pipelines. Start `fedmesh-plan-fl-tf` with `{"n_rounds":3,"epochs":"50","lr":"0.5"}` after the curated tables exist.

## Teardown

`terraform destroy` deletes the `-tf` resources. The bucket provisioners run `aws s3 rb --force`, which deletes the objects in those buckets, including models and curated Parquet. Phase 1 buckets, the state machine `fedmesh-plan-fl`, the un-suffixed tables, dashboard `fedmesh-gouvernance`, and the model package group remain. The remote state bucket is not managed by this configuration.

## Security, cost, and limitations

Domain buckets created by Terraform have Block Public Access and SSE-S3. The artifacts bucket provisioner sets Block Public Access and does not set default encryption. Queues show SSE-SQS. There is no customer managed key, no VPC, no Lake Formation, and no per-domain role. The weekly training rule is disabled. Cost is dominated by short SageMaker and Glue runs. A 3-round execution starts nine `ml.m5.large` jobs of about two minutes each. The Glue monitoring view for the captured jobs is 1 DPU-hour.

The full statement is [docs/COST_AND_SECURITY.md](docs/COST_AND_SECURITY.md). [SECURITY.md](SECURITY.md) covers the account id in the ASL files and the email local.

## Future work

Not implemented, and not described elsewhere as if it were:

- Lake Formation or any resource policy that would stop `LabRole` from reading every domain.
- A single quality specification shared by the Spark job and the DynamoDB contract.
- Parameterized account id, alert address, and bucket suffix, with a remote-state lock.
- Native `aws_s3_bucket` resources, and default encryption on the artifacts bucket.
- CI for `terraform validate`, a plan review, and the local simulation.
- Separate environments.
- Model promotion past `PendingManualApproval`.
- Secure aggregation, differential privacy, or a streaming ingest path.

## Conclusion

FedMesh keeps each domain's rows in that domain's buckets and moves a six-weight logistic model between them with FedAvg. Phase 1 executed that loop. Phase 2 is the same loop in Terraform, with an event path from a dropped CSV to a curated table, a quarantine notification, and alarms. The evidence for both phases is the execution history, the training jobs, the final objects, and the metric rows cited above. The boundary between domains is a naming and prefix boundary inside one learner account.
