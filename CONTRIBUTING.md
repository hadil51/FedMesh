# Contributing

FedMesh is a single-account proof of concept. Changes should stay traceable against the code and the published execution evidence.

- Keep Phase 1 resource names and Phase 2 `-tf` names distinct. Terraform must not adopt or destroy the hand-built resources.
- Do not commit Terraform state, `.terraform/`, Lambda or ingestion zip archives, credentials, or screenshots that contain an account id, a learner username, or an email address.
- Do not describe a control as implemented unless the Terraform, the Python, or a published screenshot shows it.
- Run `terraform fmt` from `terraform/` before submitting infrastructure changes. `terraform validate` is a local check. Do not apply against a shared lab account without agreeing the change first.
- The local simulation is `python fl_local/simulate_local.py data` from the repository root. A change to `fl_local/fl_core.py` also changes the SageMaker training job, because the same file is packaged into the training source directory.
