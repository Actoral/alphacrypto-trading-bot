"""
Hyperparameter tuning for the LightGBM signal classifier using Optuna.
Runs time-series cross-validation and saves the best model.

Usage:
    python tune_lightgbm.py [--trials 50]
"""

import argparse
import os
import pickle
import warnings

import numpy as np
import optuna
from lightgbm import LGBMClassifier
from sklearn.metrics import roc_auc_score
from sklearn.model_selection import TimeSeriesSplit
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

warnings.filterwarnings("ignore")
optuna.logging.set_verbosity(optuna.logging.WARNING)

ARTIFACTS_DIR = os.path.join(os.path.dirname(__file__), "artifacts")
N_SPLITS = 5


def load_dataset():
    """Reuse the feature engineering from train_model.py."""
    from models.train_model import build_dataset
    return build_dataset()


def objective(trial, X: np.ndarray, y: np.ndarray) -> float:
    params = {
        "n_estimators": trial.suggest_int("n_estimators", 100, 800),
        "max_depth": trial.suggest_int("max_depth", 3, 10),
        "learning_rate": trial.suggest_float("learning_rate", 0.01, 0.2, log=True),
        "subsample": trial.suggest_float("subsample", 0.5, 1.0),
        "colsample_bytree": trial.suggest_float("colsample_bytree", 0.5, 1.0),
        "min_child_samples": trial.suggest_int("min_child_samples", 10, 100),
        "reg_alpha": trial.suggest_float("reg_alpha", 1e-4, 10.0, log=True),
        "reg_lambda": trial.suggest_float("reg_lambda", 1e-4, 10.0, log=True),
        "num_leaves": trial.suggest_int("num_leaves", 15, 127),
    }

    tscv = TimeSeriesSplit(n_splits=N_SPLITS)
    aucs = []
    for train_idx, val_idx in tscv.split(X):
        pipe = Pipeline([
            ("scaler", StandardScaler()),
            ("clf", LGBMClassifier(
                **params,
                class_weight="balanced",
                random_state=42,
                n_jobs=-1,
                verbose=-1,
            )),
        ])
        pipe.fit(X[train_idx], y[train_idx])
        probs = pipe.predict_proba(X[val_idx])[:, 1]
        aucs.append(roc_auc_score(y[val_idx], probs))

    return float(np.mean(aucs))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--trials", type=int, default=50, help="Number of Optuna trials")
    args = parser.parse_args()

    print("=" * 50)
    print("  LIGHTGBM HYPERPARAMETER TUNING  [SCALPER]")
    print(f"  Trials: {args.trials} | CV folds: {N_SPLITS}")
    print("=" * 50)

    print("\n[1/3] Loading dataset...")
    X, y = load_dataset()
    print(f"  {len(X)} rows | buy rate: {y.mean():.1%}")

    print(f"\n[2/3] Running {args.trials} Optuna trials...")
    study = optuna.create_study(direction="maximize")
    study.optimize(lambda trial: objective(trial, X, y), n_trials=args.trials, show_progress_bar=True)

    best = study.best_trial
    print(f"\n  Best AUC:  {best.value:.4f}")
    print(f"  Best params:")
    for k, v in best.params.items():
        print(f"    {k}: {v}")

    print("\n[3/3] Retraining best model on full dataset...")
    best_pipe = Pipeline([
        ("scaler", StandardScaler()),
        ("clf", LGBMClassifier(
            **best.params,
            class_weight="balanced",
            random_state=42,
            n_jobs=-1,
            verbose=-1,
        )),
    ])
    best_pipe.fit(X, y)

    os.makedirs(ARTIFACTS_DIR, exist_ok=True)
    out_path = os.path.join(ARTIFACTS_DIR, "model_v1.pkl")
    with open(out_path, "wb") as f:
        pickle.dump(best_pipe, f)
    print(f"  Saved -> {out_path}")
    print("\nDone. Restart the engine to pick up the new model.")


if __name__ == "__main__":
    main()
