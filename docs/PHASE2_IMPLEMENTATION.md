# Phase 2 implementation

Phase 2 declares the platform in Terraform and adds the ingestion path. Resource names include `-tf` or `_tf`. The Phase 1 resources stay in the account. `terraform destroy` removes only the Terraform stack, and its bucket provisioners delete those buckets with `aws s3 rb --force`.

Provider constraints: Terraform `>= 1.5`, AWS provider `~> 5.0` (lock `5.100.0`), archive provider `2.8.1`, region `us-east-1`. The S3 backend is bucket `fedmesh-tfstate-482915`, key `fedmesh/terraform.tfstate`. This configuration does not create that bucket and does not configure a lock table. The default tag is `projet = fedmesh`.

## Domain storage

**Objective.** Recreate the domain boundary as code, and add a quarantine prefix the pipeline can test.

**Implementation.** `terraform/domains.tf` uses `terraform_data` provisioners. Each domain gets `fedmesh-<domain>-{raw,curated,quarantine}-tf-482915`. The artifacts bucket is `fedmesh-fl-artifacts-tf-482915`. Create calls `aws s3api create-bucket`, `put-public-access-block` (all four flags), and, for domain buckets only, `put-bucket-encryption` with `AES256`. Tags are `projet`, `domaine`, and `proprietaire` (`equipe-data-<domain>` or `equipe-plateforme-fl`). The artifacts provisioner does not set encryption. Destroy is `aws s3 rb --force`.

The configuration does not comment on why this is not `aws_s3_bucket`. The operational consequence is that drift is outside the normal resource schema, and destroy deletes bucket contents.

**Evidence.**

![Phase 2 buckets](images/phase2/infrastructure/buckets.png)

*Filter `tf-482915`: 10 buckets, public access blocked.*

## Curated tables

**Objective.** Turn an arriving CSV into Parquet the training job can read, and keep rejected rows out of that prefix.

**Implementation.** `terraform/glue.tf` defines, per domain:

- Database `fedmesh_<domain>_tf`.
- Job `job_<domain>_etl_tf`, Glue 4.0, `G.1X`, 4 workers, auto scaling, script `s3://fedmesh-fl-artifacts-tf-482915/glue/etl.py`.
- Crawler `crawler_<domain>_curated_tf` on `s3://fedmesh-<domain>-curated-tf-482915/etudiants/`.
- Workgroup `wg_<domain>_tf`, engine version 3, results under that domain's `athena-results/` prefix, `force_destroy = true`.

`terraform/etl.py` keeps a row when `id` is present, `taux_presence` is in `[0, 1]`, `moyenne` is in `[0, 20]`, `taux_devoirs_rendus` is in `[0, 1]`, `echec` is 0 or 1, `echecs_precedents` is at least 0, and `id` is unique. Accepted rows are written as Parquet, overwrite, to the curated prefix. The quarantine prefix is deleted and rewritten only when at least one row fails.

Terraform uploads the three CSVs with `aws_s3_object`. That upload is an object-created event.

**Evidence.**

![Glue job runs](images/phase2/data-validation/glue-job-runs.png)

*Seven-day view: 6 runs, 6 succeeded, 0 failed, 100 percent, 1 DPU-hour. `job_genie_etl_tf` appears four times. `job_gestion_etl_tf` and `job_informatique_etl_tf` appear once each. The page does not identify which genie run was the quarantine test.*

![Glue database](images/phase2/data-validation/glue-database.png)

*`fedmesh_genie_tf`, created 30 November 2026, 21:15:48 UTC. The catalog tree, which shows the account id, is not included.*

![Athena workgroups](images/phase2/infrastructure/workgroups.png)

*Phase 2 workgroups `wg_informatique_tf`, `wg_genie_tf`, and `wg_gestion_tf`, plus the Phase 1 workgroups and `primary`. All shown as turned on, engine version 3, IAM authentication.*

![Curated row counts](images/phase2/data-validation/athena-counts.png)

*`informatique` 600, `gestion` 450, `genie` 300.*

## Contract and the quarantine gate

**Objective.** Keep a machine-readable contract, and notify the platform owner when the ETL rejects rows.

**Implementation.** `fedmesh_contrats_donnees_tf` is on-demand, partition key `produit`, and is seeded with the three products. The seeded rules are narrower than `etl.py`: they cover `id`, `taux_presence`, `moyenne`, and `echec`. They do not list `taux_devoirs_rendus` or `echecs_precedents`. The table name in the seed is `etudiants`, while the Phase 1 seed uses `etudiants_<domain>`.

State machine `pipeline-<domain>-tf`:

1. `ETL` calls `glue:startJobRun.sync`. Retry on `Glue.ConcurrentRunsExceededException`: interval 30 seconds, max attempts 5, backoff 2. Other errors go to `AlerteEchec`.
2. `VerifierQuarantine` calls `s3:listObjectsV2` on the quarantine bucket, prefix `etudiants/`.
3. `ContratRespecte` tests `KeyCount > 0`. If true, `AlerteQuarantaine` publishes to `fedmesh-alertes-tf` with subject `FedMesh : contrat non respecte (<domain>)` and body `Des lignes du domaine <domain> ont ete mises en quarantaine.`, then `Termine`. If false, `Termine`.
4. `AlerteEchec` publishes subject `FedMesh : pipeline en echec` and then fails with `EchecPipeline`.

A clean file therefore ends in `Termine` with no alert. A file that produces quarantine objects also ends in `Termine`, after the alert. The pipeline does not stop training on its own. Training is a separate state machine and reads whatever is in the curated prefix.

**Evidence.**

![Contract items](images/phase2/data-validation/contracts.png)

*Three items in `fedmesh_contrats_donnees_tf`. Column values are truncated in the console table.*

![Ingestion pipeline graph](images/phase2/ingestion/pipeline-graph.png)

*`ETL` to `VerifierQuarantine` to `ContratRespecte`, then `Termine`, with `AlerteQuarantaine` on the failing choice and `AlerteEchec` on the catch.*

![Genie pipeline executions](images/phase2/ingestion/pipeline-executions.png)

*Three succeeded executions: `00:02:58.956`, `00:02:03.017`, `00:01:56.872`.*

![Quarantine notification](images/phase2/ingestion/quarantine-email.png)

*The genie quarantine message. The unsubscribe link was cropped.*

## Ingestion, alarms, schedule

**Objective.** Start the pipeline from an object creation, and surface failed deliveries and failed executions.

**Implementation.**

- EventBridge notification on each raw bucket.
- Rule `csv-depose-<domain>-tf` on `Object Created`, prefix `etudiants/`, target queue `fichiers-<domain>-tf`.
- Queue visibility timeout 180 seconds, long polling 10 seconds, redrive `maxReceiveCount = 3` to `dlq-<domain>-tf` (retention 14 days). The queue policy allows `events.amazonaws.com`.
- Lambda `fedmesh-demarrer-<domain>-tf`, handler `ingestion.demarrer`, timeout 30 seconds, SQS batch size 1, maximum concurrency 2. It starts `pipeline-<domain>-tf` with the SQS body as input.
- On Glue `SUCCEEDED`, rule `glue-reussi-<domain>-tf` invokes `fedmesh-catalogue-<domain>-tf`, which starts the crawler and ignores `CrawlerRunningException`.
- Rule `glue-echec-tf` matches Glue `FAILED`, `TIMEOUT`, and `ERROR` and publishes to `fedmesh-alertes-tf`.
- Alarms `fedmesh-dlq-non-vide-<domain>-tf` (`ApproximateNumberOfMessagesVisible` maximum over 60 seconds, threshold 0) and `fedmesh-sfn-echec-<name>-tf` (`ExecutionsFailed` sum, threshold 0). Missing data is `notBreaching`. Both alarm actions publish to the alert topic.
- Rule `plan-fl-hebdo-tf`, `rate(7 days)`, state `DISABLED`, input `{"n_rounds":3,"epochs":"50","lr":"0.5"}`, target `fedmesh-plan-fl-tf`.

**Evidence.**

![EventBridge rules](images/phase2/ingestion/eventbridge-rules.png)

*Filter `tf`, 7 matches, all enabled, all on the default bus. The disabled weekly rule is not in this listing.*

![Queues](images/phase2/infrastructure/queues.png)

*Six Standard queues, empty, SSE-SQS. Terraform does not set a customer managed key. The console reports the Amazon SQS managed key.*

## Federated loop, declared

**Objective.** Run the same FedAvg loop against the `-tf` buckets, with a retry when SageMaker throttles job creation.

**Implementation.** `terraform/fl.tf` builds four Lambdas from `orchestrateur/lambda_function.py` (`python3.12`, timeout 120, memory 256). Environment variables `BUCKET`, `TABLE_RUNS`, and `SNS_TOPIC_ARN` point at the `-tf` resources. The code defaults still name the Phase 1 bucket, so a function deployed without those variables would write to the wrong place.

`terraform/make_asl.py` reads the Phase 1 ASL, replaces the artifacts bucket name, appends `-tf` to the four function names, and adds a retry on `JobSageMaker` for `AmazonSageMakerException`, `ThrottlingException`, and `ResourceLimitExceeded` (interval 10 seconds, max attempts 5, backoff 2). The account id inside the ARNs is unchanged. The generated file is `terraform/fl_state_machine_tf.asl.json`. The state machine name is `fedmesh-plan-fl-tf`.

`upload_code.py` runs from a local-exec provisioner when `train.py`, `sagemaker/requirements.txt`, or `fl_core.py` changes. `TABLE_RUNS` for history is `fedmesh_runs_tf`. The publication topic is `fedmesh-modele-publie-tf`, with an email subscription to `local.email`.

**Evidence.**

![Training state machine graph](images/phase2/orchestration/stepfunctions-graph.png)

*Same round structure as Phase 1. `Termine` is checked at iteration 2.*

![Phase 2 executions](images/phase2/orchestration/fl-executions.png)

*`tf-run2` succeeded in `00:08:33.973`. `tf-run1` succeeded in `00:08:33.335`. X-Ray is disabled on the details page, which is not published because it contains role and state-machine ARNs.*

![Phase 2 training jobs](images/phase2/orchestration/training-jobs.png)

*`fedmesh-<domain>-r<round>-tf-run2` completed in about 2 minutes, plus `fedmesh-gestion-r3-tf-run1`.*

![Phase 2 final model](images/phase2/storage/final-model.png)

*`global/final/global.json`, 185.0 B, 1 December 2026, 13:28:08 UTC+1. The object ARN is an S3 ARN and does not contain the account id.*

## Observability

Dashboard `fedmesh-gouvernance-tf` plots `accuracy_locale` by domain and `accuracy_globale` / `loss_globale`, period 300 seconds, region `us-east-1`. The namespace remains `FedMesh`, shared with Phase 1, because the metric name is hardcoded in the training script and the Lambda.

![Phase 2 dashboard](images/phase2/monitoring/dashboard.png)

![Phase 2 run history](images/phase2/monitoring/runs-table.png)

*Six `plateforme` rows, all `OK`. Round 1: local mean 0.6593, received-model accuracy 0.6259. Round 2: 0.6926 and 0.6407. Round 3: 0.6963 and 0.6889. The same three pairs appear for 30 November and 1 December.*

## Helpers that still target Phase 1

`governance/seed_contrats.py`, `sagemaker/launch_training.py`, and the default bucket in `sagemaker/upload_code.py` use the names without `-tf`. They are the Phase 1 tools. The Terraform stack does not call `seed_contrats.py` or `launch_training.py`.
