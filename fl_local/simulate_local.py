"""Simulation locale du Federated Learning (sans AWS).
Usage : python simulate_local.py ../data"""
import sys

import numpy as np

from fl_core import evaluate, fedavg, init_weights, load_data, train_local

data_dir = sys.argv[1] if len(sys.argv) > 1 else "../data"
DOMAINES = ["informatique", "gestion", "genie"]
ROUNDS = 10

rng = np.random.default_rng(0)
train, test = {}, {}
for d in DOMAINES:
    X, y = load_data(f"{data_dir}/etudiants_{d}.csv")
    idx = rng.permutation(len(y))
    cut = int(0.8 * len(y))
    train[d] = (X[idx[:cut]], y[idx[:cut]])
    test[d] = (X[idx[cut:]], y[idx[cut:]])

w, b = init_weights()  # w0
print("round | " + " | ".join(f"acc {d[:4]}" for d in DOMAINES) + " | acc globale")
for t in range(1, ROUNDS + 1):
    updates = []
    for d in DOMAINES:  # chaque domaine entraine EN LOCAL
        Xd, yd = train[d]
        w_i, b_i = train_local(Xd, yd, w, b)
        updates.append((w_i, b_i, len(yd)))  # seuls w_i, b_i, n_i sortent
    w, b = fedavg(updates)  # agregation centrale
    accs = [evaluate(*test[d], w, b)[1] for d in DOMAINES]
    sizes = [len(test[d][1]) for d in DOMAINES]
    glob_acc = float(np.average(accs, weights=sizes))
    print(f"{t:5d} | " + " | ".join(f"{a:.3f}".rjust(9) for a in accs) + f" | {glob_acc:.3f}")
