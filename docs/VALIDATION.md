# Validation

Numbers in this document come from the code, from a local rerun, or from a screenshot kept under `docs/images/`. A figure that was not captured is left out.

## Local simulation

Command, from the repository root:

```bash
python fl_local/simulate_local.py data
```

The published rerun used Python 3.14.4, NumPy 2.4.1, and pandas 3.0.0. Ten rounds, learning rate 0.5, 50 epochs, 80/20 split with NumPy seed 0. The global column is the accuracy of the averaged model, weighted by each domain's test-set size.

| Round | informatique | gestion | genie | global |
|---:|---:|---:|---:|---:|
| 1 | 0.650 | 0.778 | 0.617 | 0.685 |
| 2 | 0.700 | 0.822 | 0.683 | 0.737 |
| 3 | 0.725 | 0.856 | 0.700 | 0.763 |
| 4 | 0.717 | 0.856 | 0.700 | 0.759 |
| 5 | 0.733 | 0.844 | 0.717 | 0.767 |
| 6 | 0.767 | 0.844 | 0.700 | 0.778 |
| 7 | 0.775 | 0.833 | 0.717 | 0.781 |
| 8 | 0.783 | 0.844 | 0.717 | 0.789 |
| 9 | 0.775 | 0.833 | 0.717 | 0.781 |
| 10 | 0.775 | 0.833 | 0.733 | 0.785 |

The same terminal is rendered in [local-simulation.png](images/overview/local-simulation.png). That image is the command output, not an AWS console screenshot.

## Row counts

`generate_data.py` writes 600, 450, and 300 rows. The Phase 2 Athena query against the curated tables returned the same counts:

| Domain | Rows |
|---|---:|
| informatique | 600 |
| gestion | 450 |
| genie | 300 |

![Athena row counts](images/phase2/data-validation/athena-counts.png)

*Workgroup `wg_informatique_tf`. The query completed. Queue time 62 ms, run time 863 ms, engine Athena engine version 3.*

A Phase 1 query on `fedmesh_gestion.etudiants_gestion` grouped by `echec` completed with queue time 101 ms, run time 474 ms, and 4.10 KB scanned. The result cells are not in the captured frame, so the class counts are not stated here.

## Phase 1 training execution

| Check | Result |
|---|---|
| State machine `fedmesh-plan-fl` | Active, Standard, created 28 November 2026, 15:43 UTC+1. X-Ray disabled. |
| Execution `run1` | Succeeded, 28 November 2026, 15:44:56 to 15:53:03, duration `00:08:06.992`. |
| Execution `run3` | Input `{"n_rounds":3,"epochs":"50","lr":"0.5"}`. Nine training jobs `fedmesh-<domain>-r<1..3>-run3` reached `Completed` in about 2 minutes on 30 November 2026. |
| Final object | `global/final/global.json`, 189.0 B, 30 November 2026, 21:01 UTC+1. |
| Notification | Subject `FedMesh : modele global publie`. Body states that training finished after 3 rounds and gives the final object URI. |
| Registry | Versions 1 through 4 of `fedmesh-risque-echec` were observed as `PendingManualApproval`. The listing is not published because every row contains an account-scoped ARN. |

Execution `run2` was visible as `Failed` with a duration of about one second. The failure cause is not in the captured page, so it is not stated.

## Phase 2 data path

| Check | Result |
|---|---|
| Buckets matching `tf-482915` | 10, public access blocked. |
| Glue runs, 7-day view | 6 total, 6 succeeded, 0 failed, 1 DPU-hour. Workers: 4 × `G.1X`. |
| Catalog database `fedmesh_genie_tf` | Description `Base de donnees du domaine genie (Terraform)`. Created 30 November 2026, 21:15:48 UTC. |
| Contracts table | 3 items, products `etudiants_gestion`, `etudiants_genie`, `etudiants_informatique`. |
| Queues | 6 Standard queues, 0 messages available, 0 in flight, SSE-SQS. Created 1 December 2026, 13:36. |
| EventBridge | 7 enabled rules on the default bus: three `csv-depose-*`, `glue-echec-tf`, three `glue-reussi-*`. |
| `pipeline-genie-tf` | Three succeeded executions, durations `00:02:58.956`, `00:02:03.017`, and `00:01:56.872`. |
| Quarantine notification | Subject `FedMesh : contrat non respecte (genie)`. |

The weekly rule `plan-fl-hebdo-tf` is declared `DISABLED` in `terraform/alarms.tf`. It is not one of the seven rules in the captured EventBridge listing.

## Phase 2 federated executions

| Execution | Status | Window (UTC+1) | Duration |
|---|---|---|---|
| `tf-run1` | Succeeded | 30 November 2026, 22:58:54–23:07:27 | `00:08:33.335` |
| `tf-run2` | Succeeded | 1 December 2026, 13:19:34–13:28:08 | `00:08:33.973` |

Training jobs `fedmesh-<domain>-r<1..3>-tf-run2` reached `Completed` in about 2 minutes. The final object for that run is `global/final/global.json`, 185.0 B, last modified 1 December 2026, 13:28:08 UTC+1. The S3 URI has no account id. The object page also shows an S3 canonical owner id, which is omitted from the prose.

DynamoDB `fedmesh_runs_tf` returned six `plateforme` items, all `statut = OK`, `etape = fl_round`. Two executions recorded the same three pairs:

| Round | Mean local accuracy | Accuracy of the received model |
|---:|---:|---:|
| 1 | 0.6593 | 0.6259 |
| 2 | 0.6926 | 0.6407 |
| 3 | 0.6963 | 0.6889 |

The table shows that pair twice, once on 30 November and once on 1 December. The screenshot does not explain the match. The local 10-round table above is a different procedure and is not expected to equal these three AWS rounds.

## What was not measured

No latency distribution, no cost invoice, no comparison against a pooled model on a central holdout, and no measurement of privacy loss. The dashboards show the direction of the custom metrics for the captured window. Exact axis endpoints are not transcribed from the charts.
