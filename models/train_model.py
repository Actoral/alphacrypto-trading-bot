import xgboost as xgb
from sklearn.model_selection import RandomizedSearchCV, train_test_split
import pickle
import numpy as np

# ============================
# 1. Load your existing model (optional)
# ============================
with open('your_model.pkl', 'rb') as f:   # or whatever your file is called
    model = pickle.load(f)

# ============================
# 2. Prepare your data
# ============================
# X = your features (pandas DataFrame or numpy array)
# y = your target (0 or 1)

X_train, X_test, y_train, y_test = train_test_split(X, y, test_size=0.2, random_state=42)

# ============================
# 3. Define the parameter grid
# ============================
param_grid = {
    'n_estimators': [300, 500, 800],
    'max_depth': [4, 6, 8, 10],
    'learning_rate': [0.05, 0.08, 0.1],
    'subsample': [0.7, 0.8, 0.9],
    'colsample_bytree': [0.7, 0.8, 0.9],
    'min_child_weight': [1, 3, 5]
}

# ============================
# 4. Create base model
# ============================
xgb_model = xgb.XGBClassifier(
    objective='binary:logistic',
    eval_metric='auc',           # or 'logloss'
    random_state=42,
    n_jobs=-1
)

# ============================
# 5. Hyperparameter Tuning (This is where param_grid is used)
# ============================
random_search = RandomizedSearchCV(
    estimator=xgb_model,
    param_distributions=param_grid,
    n_iter=30,                    # Try 30 random combinations (good balance)
    scoring='roc_auc',            # Change to 'accuracy' if you prefer
    cv=5,                         # 5-fold cross validation
    verbose=2,
    random_state=42,
    n_jobs=-1
)

# Fit the model
random_search.fit(X_train, y_train)

# ============================
# 6. Results
# ============================
print("Best parameters found:")
print(random_search.best_params_)

print("\nBest AUC score:")
print(random_search.best_score_)

# Best model
best_model = random_search.best_estimator_

# Save the best model
with open('best_xgboost_model.pkl', 'wb') as f:
    pickle.dump(best_model, f)