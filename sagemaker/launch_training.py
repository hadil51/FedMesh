"""Lance UN job d'entrainement SageMaker pour UN domaine.
Usage : python launch_training.py --domaine informatique --round 1"""
import argparse
import io
import json
import tarfile
import time
from datetime import datetime, timezone
from pathlib import Path

import boto3

REGION = "us-east-1"
SUFFIXE = "482915"
FL_BUCKET = f"fedmesh-fl-artifacts-{SUFFIXE}"
IMAGE = f"683313688378.dkr.ecr.{REGION}.amazonaws.com/sagemaker-scikit-learn:1.2-1-cpu-py3"
INSTANCE = "ml.m5.large"  # Learner Lab : seulement medium / large / xlarge

HERE = Path(__file__).parent
parser = argparse.ArgumentParser()
parser.add_argument("--domaine", required=True, choices=["informatique", "gestion", "genie"])
parser.add_argument("--round", type=int, default=1)
parser.add_argument("--epochs", default="50")
parser.add_argument("--lr", default="0.5")
a = parser.parse_args()

account = boto3.client("sts", region_name=REGION).get_caller_identity()["Account"]
role = f"arn:aws:iam::{account}:role/LabRole"
s3 = boto3.client("s3", region_name=REGION)
sm = boto3.client("sagemaker", region_name=REGION)

# 1) Empaqueter le code et l'envoyer dans fl-artifacts
buf = io.BytesIO()
with tarfile.open(fileobj=buf, mode="w:gz") as tar:
    tar.add(HERE / "train.py", arcname="train.py")
    tar.add(HERE / "requirements.txt", arcname="requirements.txt")
    tar.add(HERE.parent / "fl_local" / "fl_core.py", arcname="fl_core.py")
buf.seek(0)
s3.upload_fileobj(buf, FL_BUCKET, "code/sourcedir.tar.gz")

# 2) Entrees : donnees curated du domaine (+ modele global si round > 1)
inputs = [{
    "ChannelName": "train",
    "DataSource": {"S3DataSource": {
        "S3DataType": "S3Prefix",
        "S3Uri": f"s3://fedmesh-{a.domaine}-curated-{SUFFIXE}/etudiants/",
        "S3DataDistributionType": "FullyReplicated"}},
}]
if a.round > 1:
    inputs.append({
        "ChannelName": "global",
        "DataSource": {"S3DataSource": {
            "S3DataType": "S3Prefix",
            "S3Uri": f"s3://{FL_BUCKET}/global/round_{a.round - 1}/",
            "S3DataDistributionType": "FullyReplicated"}},
    })

job = f"fedmesh-{a.domaine}-r{a.round}-{int(time.time())}"
sm.create_training_job(
    TrainingJobName=job,
    AlgorithmSpecification={"TrainingImage": IMAGE, "TrainingInputMode": "File"},
    RoleArn=role,
    InputDataConfig=inputs,
    OutputDataConfig={"S3OutputPath": f"s3://{FL_BUCKET}/local-weights/{a.domaine}/round_{a.round}/"},
    ResourceConfig={"InstanceType": INSTANCE, "InstanceCount": 1, "VolumeSizeInGB": 5},
    StoppingCondition={"MaxRuntimeInSeconds": 900},
    HyperParameters={
        "sagemaker_program": json.dumps("train.py"),
        "sagemaker_submit_directory": json.dumps(f"s3://{FL_BUCKET}/code/sourcedir.tar.gz"),
        "sagemaker_region": json.dumps(REGION),
        "sagemaker_container_log_level": "20",
        "epochs": a.epochs, "lr": a.lr, "domaine": a.domaine,
    },
    Tags=[{"Key": "projet", "Value": "fedmesh"},
          {"Key": "domaine", "Value": a.domaine},
          {"Key": "proprietaire", "Value": f"equipe-data-{a.domaine}"}],
)
print("Job lance :", job)

# 3) Attendre la fin
while True:
    d = sm.describe_training_job(TrainingJobName=job)
    status = d["TrainingJobStatus"]
    print(" statut :", status, d.get("SecondaryStatus", ""))
    if status in ("Completed", "Failed", "Stopped"):
        break
    time.sleep(20)

if status == "Completed":
    print("OK -> poids locaux :", d["ModelArtifacts"]["S3ModelArtifacts"])
else:
    print("ECHEC :", d.get("FailureReason"))

# 4) Historique des executions (gouvernance) : table DynamoDB fedmesh_runs
try:
    boto3.resource("dynamodb", region_name=REGION).Table("fedmesh_runs").put_item(Item={
        "domaine": a.domaine,
        "horodatage": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "etape": "sagemaker_training",
        "round": a.round,
        "statut": status,
        "job": job,
        "duree_secondes": int(d.get("TrainingTimeInSeconds", 0)),
    })
    print("run enregistre dans fedmesh_runs")
except Exception as e:
    print("run non enregistre :", e)
