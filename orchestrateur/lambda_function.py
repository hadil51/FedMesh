"""Les 4 Lambdas du plan Federated Learning (Python pur, sans numpy).
Meme fichier colle dans 4 fonctions Lambda ; seul le Handler change :
  fedmesh-fl-initialiser -> lambda_function.initialiser   (A)
  fedmesh-fl-agreger     -> lambda_function.agreger       (C)
  fedmesh-fl-evaluer     -> lambda_function.evaluer       (D)
  fedmesh-fl-publier     -> lambda_function.publier       (F)
"""
import io
import json
import os
import tarfile
from datetime import datetime, timezone

import boto3

REGION = os.environ.get("AWS_REGION", "us-east-1")
BUCKET = os.environ.get("BUCKET", "fedmesh-fl-artifacts-482915")
DOMAINES = ["informatique", "gestion", "genie"]
NB_FEATURES = 6  # taux_presence, moyenne, heures_etude_semaine, taux_devoirs_rendus,
#                  echecs_precedents, travaille_temps_partiel

s3 = boto3.client("s3", region_name=REGION)
cloudwatch = boto3.client("cloudwatch", region_name=REGION)
dynamodb = boto3.resource("dynamodb", region_name=REGION)
sns = boto3.client("sns", region_name=REGION)
sagemaker = boto3.client("sagemaker", region_name=REGION)


def _put_json(key, obj):
    s3.put_object(Bucket=BUCKET, Key=key, Body=json.dumps(obj).encode(), ContentType="application/json")


def _get_json(key):
    return json.loads(s3.get_object(Bucket=BUCKET, Key=key)["Body"].read())


# --------------------------------------------------------------------------- A
def initialiser(event, context):
    """Cree le modele global w0 (tout a zero) : global/round_0/global.json"""
    _put_json("global/round_0/global.json",
              {"round": 0, "w": [0.0] * NB_FEATURES, "b": 0.0, "n_total": 0})
    print("w0 ecrit dans fl-artifacts")
    return {"round": 1, "domaines": DOMAINES}


# --------------------------------------------------------------------------- C
def _lire_poids_locaux(domaine, rnd):
    """Trouve le model.tar.gz le plus recent du domaine pour ce round et lit local_weights.json"""
    prefix = f"local-weights/{domaine}/round_{rnd}/"
    objets = s3.list_objects_v2(Bucket=BUCKET, Prefix=prefix).get("Contents", [])
    archives = [o for o in objets if o["Key"].endswith("model.tar.gz")]
    if not archives:
        raise RuntimeError(f"Aucun poids local trouve pour {domaine} au round {rnd} ({prefix})")
    cle = max(archives, key=lambda o: o["LastModified"])["Key"]
    corps = s3.get_object(Bucket=BUCKET, Key=cle)["Body"].read()
    with tarfile.open(fileobj=io.BytesIO(corps), mode="r:gz") as tar:
        return json.load(tar.extractfile("local_weights.json"))


def fedavg(mises_a_jour):
    """mises_a_jour = [(w_i, b_i, n_i)]  ->  w = somme (n_i / n) * w_i"""
    n_total = sum(n for _, _, n in mises_a_jour)
    w = [sum((n / n_total) * w_i[k] for w_i, _, n in mises_a_jour) for k in range(NB_FEATURES)]
    b = sum((n / n_total) * b_i for _, b_i, n in mises_a_jour)
    return w, b, n_total


def agreger(event, context):
    """FedAvg : lit les poids locaux des domaines, ecrit le modele global du round."""
    rnd = int(event["round"])
    locaux = [_lire_poids_locaux(d, rnd) for d in event["domaines"]]
    w, b, n_total = fedavg([(l["w"], l["b"], l["n"]) for l in locaux])
    _put_json(f"global/round_{rnd}/global.json", {"round": rnd, "w": w, "b": b, "n_total": n_total})
    print(f"round {rnd} : modele global ecrit (n_total={n_total})")
    # On ne renvoie QUE des metriques (jamais de donnees)
    return [{"domaine": l["domaine"], "n": l["n"], "n_test": l["n_test"],
             "accuracy_locale": l["accuracy"], "loss_locale": l["loss"],
             "accuracy_modele_recu": l["global_accuracy"], "loss_modele_recu": l["global_loss"]}
            for l in locaux]


# --------------------------------------------------------------------------- D
def evaluer(event, context):
    """Metriques globales du round -> CloudWatch (+ historique DynamoDB).
    Les jeux de test restent dans les domaines : on combine leurs resultats,
    ponderes par la taille de chaque jeu de test."""
    rnd = int(event["round"])
    res = event["agregation"]
    n_test = sum(r["n_test"] for r in res)
    acc_recu = sum(r["accuracy_modele_recu"] * r["n_test"] for r in res) / n_test
    loss_recu = sum(r["loss_modele_recu"] * r["n_test"] for r in res) / n_test
    acc_loc = sum(r["accuracy_locale"] * r["n_test"] for r in res) / n_test

    dim = [{"Name": "Domaine", "Value": "global"}]
    cloudwatch.put_metric_data(Namespace="FedMesh", MetricData=[
        {"MetricName": "accuracy_globale", "Dimensions": dim, "Value": acc_recu},
        {"MetricName": "loss_globale", "Dimensions": dim, "Value": loss_recu},
        {"MetricName": "round_fl", "Dimensions": dim, "Value": rnd},
    ])
    for r in res:
        cloudwatch.put_metric_data(Namespace="FedMesh", MetricData=[{
            "MetricName": "accuracy_modele_global",
            "Dimensions": [{"Name": "Domaine", "Value": r["domaine"]}],
            "Value": r["accuracy_modele_recu"]}])

    try:
        dynamodb.Table(os.environ.get("TABLE_RUNS", "fedmesh_runs")).put_item(Item={
            "domaine": "plateforme",
            "horodatage": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "etape": "fl_round", "round": rnd, "statut": "OK",
            "accuracy_modele_recu": str(round(acc_recu, 4)),
            "accuracy_locale_moyenne": str(round(acc_loc, 4)),
        })
    except Exception as e:  # l'historique ne doit jamais casser le round
        print("historique non ecrit :", e)

    print(f"round {rnd} : accuracy du modele global recu = {acc_recu:.4f}")
    return {"round": rnd, "accuracy_globale": acc_recu, "loss_globale": loss_recu,
            "accuracy_locale_moyenne": acc_loc}


# --------------------------------------------------------------------------- F
def publier(event, context):
    """Copie le modele final, l'enregistre dans le Model Registry et notifie par SNS."""
    rnd = int(event["round"])
    final = _get_json(f"global/round_{rnd}/global.json")
    _put_json("global/final/global.json", final)

    # Archive model.tar.gz (format attendu par SageMaker)
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        donnees = json.dumps(final).encode()
        info = tarfile.TarInfo("global.json")
        info.size = len(donnees)
        tar.addfile(info, io.BytesIO(donnees))
    cle_modele = f"models/round_{rnd}/model.tar.gz"
    s3.put_object(Bucket=BUCKET, Key=cle_modele, Body=buf.getvalue())

    groupe = "fedmesh-risque-echec"
    version = None
    try:
        try:
            sagemaker.create_model_package_group(
                ModelPackageGroupName=groupe,
                ModelPackageGroupDescription="Modele global FedAvg : prediction du risque d'echec des etudiants",
                Tags=[{"Key": "projet", "Value": "fedmesh"}, {"Key": "domaine", "Value": "plateforme"},
                      {"Key": "proprietaire", "Value": "equipe-plateforme-fl"}])
        except sagemaker.exceptions.ClientError as e:
            if "already exist" not in str(e):
                raise
        rep = sagemaker.create_model_package(
            ModelPackageGroupName=groupe,
            ModelPackageDescription=f"FedAvg apres {rnd} rounds",
            ModelApprovalStatus="PendingManualApproval",
            InferenceSpecification={
                "Containers": [{
                    "Image": f"683313688378.dkr.ecr.{REGION}.amazonaws.com/sagemaker-scikit-learn:1.2-1-cpu-py3",
                    "ModelDataUrl": f"s3://{BUCKET}/{cle_modele}"}],
                "SupportedContentTypes": ["text/csv"],
                "SupportedResponseMIMETypes": ["text/csv"]})
        version = rep["ModelPackageArn"]
        print("modele enregistre :", version)
    except Exception as e:  # Learner Lab : le Registry peut etre limite
        print("Model Registry indisponible :", e)

    topic = os.environ.get("SNS_TOPIC_ARN")
    if topic:
        sns.publish(TopicArn=topic, Subject="FedMesh : modele global publie",
                    Message=f"Entrainement federe termine apres {rnd} rounds.\n"
                            f"Modele : s3://{BUCKET}/global/final/global.json\n"
                            f"Model Registry : {version or 'non enregistre'}")
    return {"round": rnd, "modele": f"s3://{BUCKET}/global/final/global.json", "registry": version}

