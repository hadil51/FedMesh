# Phase 1 implementation

Phase 1 is the hand-built proof of concept. Resources were created in the console and by the helper scripts. Names do not contain `-tf`. The same account later received the Terraform stack, which uses a different suffix so both can exist.

The learner account, `LabRole`, and region `us-east-1` are constraints of the lab, not design choices.

## Data products

**Objective.** Give each domain a place to land a CSV and a place to read Parquet, without copying rows into a shared database.

**Implementation.** `generate_data.py` writes three CSVs (seed 42). The files committed under `data/` and `etudiants/` are those datasets. Each domain bucket pair is `fedmesh-<domain>-raw-482915` and `fedmesh-<domain>-curated-482915`. The shared bucket is `fedmesh-fl-artifacts-482915`.

Phase 1 has no quarantine bucket. Quality filtering was done in the visual Glue jobs `job_<domain>_etl`. Those jobs are not the Spark script added later in `terraform/etl.py`.

**Resources.** S3 buckets, Glue databases `fedmesh_<domain>`, crawlers over the curated prefix, Athena workgroups `wg_<domain>`.

**Evidence.** The artifacts bucket contains `code/`, `global/`, `local-weights/`, and `models/`. `global/` contains `final/` and `round_0` through `round_3`. `local-weights/` contains one prefix per domain.

![Artifacts prefixes](images/phase1/storage/artifacts-prefixes.png)

![Global rounds](images/phase1/storage/global-rounds.png)

![Local weight prefixes](images/phase1/storage/local-weights-domains.png)

The `gestion` workgroup was created with engine version 3, IAM authentication, and result location `s3://fedmesh-gestion-curated-482915/athena-results/`. The workgroup detail page is not published because its ARN includes the account id.

## Contract registry

**Objective.** Store, per data product, the owner, the format, the target, and the rules a consumer can read.

**Implementation.** `governance/seed_contrats.py` writes three items to `fedmesh_contrats_donnees` (partition key `produit`). The product ids are `etudiants_informatique`, `etudiants_gestion`, and `etudiants_genie`. Each item points at Glue database `fedmesh_<domain>`, table `etudiants_<domain>`, location `s3://fedmesh-<domain>-curated-482915/etudiants/`, format `parquet`, target `echec`. The stored rules are: `id` complete and unique, `taux_presence` in `[0, 1]`, `moyenne` in `[0, 20]`, `echec` in `{0, 1}`.

**Evidence.** The script is the record. The Phase 2 console listing of the parallel table is in [Phase 2](PHASE2_IMPLEMENTATION.md).

## Federated loop

**Objective.** Run a fixed number of FedAvg rounds without loading student frames into the central functions.

**Implementation.** Four handlers in `orchestrateur/lambda_function.py`:

| Function | Handler | Role in the round |
|---|---|---|
| `fedmesh-fl-initialiser` | `lambda_function.initialiser` | Writes `global/round_0/global.json` as zeros. |
| `fedmesh-fl-agreger` | `lambda_function.agreger` | Downloads each domain archive, applies FedAvg, writes the next global JSON and `model.tar.gz`. |
| `fedmesh-fl-evaluer` | `lambda_function.evaluer` | Averages reported metrics by `n_test`, writes CloudWatch and `fedmesh_runs`. |
| `fedmesh-fl-publier` | `lambda_function.publier` | Copies the final JSON, writes the model archive, registers a package, publishes SNS. |

Runtime is Python. Timeout and memory for the Phase 1 functions were set in the console. The Phase 2 equivalents are `python3.12`, 120 seconds, 256 MB. Default environment values in code point at the Phase 1 bucket and at `fedmesh_runs`.

The state machine is `orchestrateur/fl_state_machine.asl.json`, deployed as `fedmesh-plan-fl` (Standard). The graph is `Initialiser`, then a Map `EntrainerTrois` (`MaxConcurrency` 3), then `Agreger`, `Evaluer`, a choice on the round index, and either `RoundSuivant` or `Publier`. `EchecFL` is the failure path. There is no SageMaker retry in this definition. Phase 2 adds one.

Training jobs use image `683313688378.dkr.ecr.us-east-1.amazonaws.com/sagemaker-scikit-learn:1.2-1-cpu-py3`, instance `ml.m5.large`, volume 5 GB, maximum runtime 900 seconds. The image account `683313688378` is the public AWS SageMaker account, not the learner account. `sagemaker/upload_code.py` packs `train.py`, `requirements.txt` (`pyarrow`), and `fl_local/fl_core.py` into `code/sourcedir.tar.gz`.

`publier` calls `create_model_package` on group `fedmesh-risque-echec` with `PendingManualApproval`. A registry error is caught and logged. The topic is `fedmesh-modele-publie`.

**Evidence.**

![Step Functions graph, execution run3](images/phase1/orchestration/stepfunctions-graph.png)

*The graph reached `Termine` with the check on `Iteration #2`, which is the third round (rounds are zero-based in the ASL).*

![Execution run1](images/phase1/orchestration/execution-run1.png)

*`run1` succeeded in `00:08:06.992`.*

![Training jobs for run3](images/phase1/machine-learning/training-jobs.png)

*Nine jobs, all `Completed`, about 2 minutes, instance `ml.m5.large`.*

![Final global model](images/phase1/storage/final-model.png)

*`global/final/global.json`, 189.0 B, 30 November 2026, 21:01 UTC+1.*

![Publication email](images/phase1/monitoring/publish-email.png)

*Subject `FedMesh : modele global publie`. The registry line and the subscriber address were cropped out of the source page.*

## Observability

**Objective.** Keep one view of per-domain accuracy and of the received global model.

**Implementation.** `sagemaker/train.py` emits `accuracy_locale` and `loss_locale`. `evaluer` emits `accuracy_locale_moyenne`, `loss_locale_moyenne`, `accuracy_globale`, and `loss_globale`, dimensioned by domain or by `plateforme`. Namespace: `FedMesh`. Dashboard: `fedmesh-gouvernance`. History table: `fedmesh_runs`, partition key `domaine`, sort key `horodatage`.

**Evidence.**

![Governance dashboard](images/phase1/monitoring/dashboard.png)

*Per-domain local accuracy, and global accuracy rising while global loss falls, for the captured window. Axis endpoints are not transcribed from the chart.*

![Run history](images/phase1/monitoring/run-history.png)

*Visible `plateforme` rows: local mean accuracy 0.6278, 0.6611, 0.6694. Accuracy of the model received at the start of the round: 0.5972, 0.5972, 0.6361.*

## What Phase 1 does not include

No EventBridge ingestion, no SQS, no dead-letter queue, no quarantine bucket, no CloudWatch alarm, and no weekly schedule. Those are Phase 2. Phase 1 also does not retry a throttled SageMaker `CreateTrainingJob`.
