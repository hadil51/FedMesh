"""Coeur du Federated Learning : regression logistique + FedAvg (numpy pur).
Ce meme fichier sera reutilise dans SageMaker (entrainement) et Lambda (agregation)."""
import glob
import os

import numpy as np
import pandas as pd

FEATURES = ["taux_presence", "moyenne", "heures_etude_semaine",
            "taux_devoirs_rendus", "echecs_precedents", "travaille_temps_partiel"]
TARGET = "echec"
# Echelles FIXES et identiques pour tous les domaines (sinon les poids
# ne seraient pas comparables entre domaines).
SCALES = np.array([1.0, 20.0, 40.0, 1.0, 5.0, 1.0])


def load_data(path):
    """Lit un fichier ou un dossier (.parquet ou .csv) et renvoie X, y."""
    if os.path.isdir(path):
        files = sorted(glob.glob(os.path.join(path, "*.parquet")))
        if files:
            df = pd.concat([pd.read_parquet(f) for f in files])
        else:
            df = pd.concat([pd.read_csv(f) for f in sorted(glob.glob(os.path.join(path, "*.csv")))])
    elif path.endswith(".parquet"):
        df = pd.read_parquet(path)
    else:
        df = pd.read_csv(path)
    X = df[FEATURES].to_numpy(dtype=float) / SCALES
    y = df[TARGET].to_numpy(dtype=float)
    return X, y


def sigmoid(z):
    return 1.0 / (1.0 + np.exp(-z))


def init_weights():
    """w0 : modele global initial (tout a zero)."""
    return np.zeros(len(FEATURES)), 0.0


def train_local(X, y, w, b, epochs=50, lr=0.5):
    """Entrainement LOCAL : descente de gradient a partir des poids globaux."""
    w = w.copy()
    n = len(y)
    for _ in range(epochs):
        p = sigmoid(X @ w + b)
        w -= lr * (X.T @ (p - y) / n)
        b -= lr * float(np.mean(p - y))
    return w, b


def evaluate(X, y, w, b):
    p = sigmoid(X @ w + b)
    eps = 1e-9
    loss = float(-np.mean(y * np.log(p + eps) + (1 - y) * np.log(1 - p + eps)))
    acc = float(np.mean((p >= 0.5) == (y == 1)))
    return loss, acc


def fedavg(updates):
    """updates = [(w_i, b_i, n_i), ...]  ->  w = somme (n_i/n) * w_i"""
    n_total = sum(n for _, _, n in updates)
    w = sum((n / n_total) * w_i for w_i, _, n in updates)
    b = sum((n / n_total) * b_i for _, b_i, n in updates)
    return w, b
