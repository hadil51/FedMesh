# Deployment and teardown

This deploys the Phase 2 stack in `us-east-1`. It does not create the Phase 1 resources. Those were built in the console and are documented in [Phase 1](PHASE1_IMPLEMENTATION.md).

The stack was exercised in an AWS Academy account with `LabRole`. `launch_training.py` records the learner-lab instance constraint: `ml.m5.large` is the training size used here (`ml.m5.medium`, `ml.m5.large`, and `ml.m5.xlarge` are the sizes the script comment allows). Do not treat this as a multi-account production pipeline.

## Prerequisites

| Requirement | What the repository expects |
|---|---|
| Terraform | `>= 1.5`. The committed lock is AWS provider `5.100.0` and archive provider `2.8.1`. |
| AWS CLI | Used by the bucket provisioners and by `sagemaker/upload_code.py`. |
| Region | `us-east-1`. The provider, the backend, and the training image URI are fixed to that region. |
| Credentials | A principal that can assume `LabRole` and can create the resources in `terraform/`. |
| Python | Lambda runtime is `python3.12`. The local simulation was run with Python 3.14.4. |
| State bucket | `fedmesh-tfstate-482915` must already exist. This configuration does not create it. The backend has no DynamoDB lock table. |
| Alert address | `local.email` in `terraform/fl.tf`. Replace it before apply. Do not commit a personal address. |

There are no Terraform input variables. Names, the email, and the `482915` suffix are locals. The two Step Functions JSON files contain a concrete account id in Lambda and role ARNs. They work only for the account they were exported from. Replace those ARNs before applying in another account. `terraform/make_asl.py` rewrites the Phase 1 file into the Phase 2 file and keeps the same account id.

## Local simulation

From the repository root, with the dependencies in `requirements.txt`:

```bash
python fl_local/simulate_local.py data
```

This does not call AWS. It trains for 10 rounds on `data/etudiants_*.csv`.

## Terraform workflow

```bash
cd terraform
terraform init
terraform fmt -check -recursive
terraform validate
terraform plan
terraform apply
```

`apply` does more than create empty resources:

- It creates nine domain buckets and the artifacts bucket through the AWS CLI, with Block Public Access. Domain buckets also receive SSE-S3.
- It uploads `etl.py` and the three CSVs. The CSV upload emits `Object Created` and starts `pipeline-<domain>-tf`.
- It packages `orchestrateur/lambda_function.py` and `terraform/ingestion.py` into zip files. Those zips are gitignored.
- It runs `python ../sagemaker/upload_code.py` with `BUCKET=fedmesh-fl-artifacts-tf-482915`.

Confirm the SNS subscriptions from the inbox before expecting alert or publication mail. AWS will not deliver to an unconfirmed endpoint.

## Start a federated run

After the curated crawlers have written the `etudiants` tables, start the training state machine. Use the ARN printed by the `state_machine_arn` output. Do not paste an account id into the repository.

```bash
aws stepfunctions start-execution \
  --state-machine-arn "$STATE_MACHINE_ARN" \
  --name tf-run3 \
  --input "{\"n_rounds\":3,\"epochs\":\"50\",\"lr\":\"0.5\"}"
```

The captured Phase 1 execution `run3` used that same input. The disabled weekly rule `plan-fl-hebdo-tf` would send the same JSON on a 7-day rate if it were enabled.

A single domain job, outside the state machine, can be started with:

```bash
python sagemaker/launch_training.py --domaine informatique --round 1
```

That helper targets the Phase 1 bucket names (`fedmesh-fl-artifacts-482915` and `fedmesh-<domain>-curated-482915`), not the `-tf` buckets.

## Checks

- S3: ten buckets matching `tf-482915` (nine domain buckets and the artifacts bucket).
- Athena, workgroup `wg_informatique_tf`: the three curated tables count 600, 450, and 300 rows. See [Validation](VALIDATION.md).
- Glue monitoring: `job_<domain>_etl_tf` reaches `SUCCEEDED`.
- Step Functions: `pipeline-<domain>-tf` reaches `Termine`. A non-zero quarantine count still reaches `Termine` after the alert state.
- `fedmesh-plan-fl-tf` reaches `Termine`. Training jobs `fedmesh-<domain>-r<round>-<execution>` reach `Completed`.
- `global/final/global.json` appears in the artifacts bucket. The Phase 2 object from 1 December 2026 is 185 bytes.

## Teardown

```bash
cd terraform
terraform destroy
```

This removes Terraform-managed resources only.

- Domain and artifact buckets are deleted with `aws s3 rb --force`. Objects in those buckets, including curated Parquet, quarantine files, and model artifacts, are deleted with the bucket.
- DynamoDB tables `fedmesh_contrats_donnees_tf` and `fedmesh_runs_tf` are destroyed. The contract items go with them.
- Phase 1 buckets, tables, functions, the state machine `fedmesh-plan-fl`, dashboard `fedmesh-gouvernance`, and model package group `fedmesh-risque-echec` are not in this state. Destroy does not remove them.
- The remote state bucket `fedmesh-tfstate-482915` is not managed by this configuration. Emptying or deleting it is a separate action, and it should happen only after the state is no longer needed.
- SageMaker training jobs that already completed are historical API objects. Destroy does not delete Model Registry packages. The publish Lambda creates those with the SageMaker API, and there is no Terraform resource for the package group.
- Confirm both SNS subscriptions are gone if the topics are destroyed while a subscription is still pending.

Take a copy of any artifact you still need before destroy. `global/final/global.json` lives in a bucket that destroy deletes.
