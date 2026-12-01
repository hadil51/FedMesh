"""Script d'entrainement LOCAL execute par SageMaker (un job par domaine).
Entree : donnees curated du domaine (+ optionnel : modele global du round precedent)
Sortie : local_weights.json (poids w_i, biais b_i, nombre de lignes n_i)."""
import argparse
import json
import os

import numpy as np

from fl_core import evaluate, init_weights, load_data, train_local

parser = argparse.ArgumentParser()
parser.add_argument("--epochs", type=int, default=50)
parser.add_argument("--lr", type=float, default=0.5)
parser.add_argument("--domaine", default="inconnu")
args, _ = parser.parse_known_args()

train_dir = os.environ.get("SM_CHANNEL_TRAIN", "/opt/ml/input/data/train")
global_dir = os.environ.get("SM_CHANNEL_GLOBAL")  # absent au round 1
model_dir = os.environ.get("SM_MODEL_DIR", "/opt/ml/model")

X, y = load_data(train_dir)
# Decoupage 80/20 deterministe (meme graine a chaque round) :
# on entraine sur 80 %, on teste sur 20 % que le modele n'a jamais vus.
idx = np.random.default_rng(0).permutation(len(y))
cut = int(0.8 * len(y))
X_train, y_train = X[idx[:cut]], y[idx[:cut]]
X_test, y_test = X[idx[cut:]], y[idx[cut:]]
print(f"domaine={args.domaine} train={len(y_train)} test={len(y_test)}")

if global_dir and os.path.exists(os.path.join(global_dir, "global.json")):
    with open(os.path.join(global_dir, "global.json")) as f:
        g = json.load(f)
    w, b = np.array(g["w"]), float(g["b"])
    print("depart : modele global recu")
else:
    w, b = init_weights()
    print("depart : w0 (zeros)")

# 1) Evaluer le modele GLOBAL recu (avant tout entrainement) sur le jeu de test local
g_loss, g_acc = evaluate(X_test, y_test, w, b)
print(f"modele global recu : loss={g_loss:.4f} accuracy={g_acc:.4f}")

# 2) Entrainement local, puis evaluation du modele local
w, b = train_local(X_train, y_train, w, b, epochs=args.epochs, lr=args.lr)
loss, acc = evaluate(X_test, y_test, w, b)
print(f"modele local : loss={loss:.4f} accuracy={acc:.4f}")

# Metriques envoyees a CloudWatch (dashboard de gouvernance)
try:
    import boto3
    dim = [{"Name": "Domaine", "Value": args.domaine}]
    boto3.client("cloudwatch", region_name=os.environ.get("AWS_REGION", "us-east-1")).put_metric_data(
        Namespace="FedMesh",
        MetricData=[
            {"MetricName": "accuracy_locale", "Dimensions": dim, "Value": acc},
            {"MetricName": "loss_locale", "Dimensions": dim, "Value": loss},
        ],
    )
    print("metriques publiees dans CloudWatch")
except Exception as e:  # ne jamais bloquer l'entrainement
    print("metriques non publiees :", e)

os.makedirs(model_dir, exist_ok=True)
with open(os.path.join(model_dir, "local_weights.json"), "w") as f:
    json.dump({"domaine": args.domaine, "w": w.tolist(), "b": b, "n": int(len(y_train)),
               "n_test": int(len(y_test)), "loss": loss, "accuracy": acc,
               "global_loss": g_loss, "global_accuracy": g_acc}, f)
