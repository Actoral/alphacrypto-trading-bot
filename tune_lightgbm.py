import lightgbm as lgb
from sklearn.model_selection import RandomizedSearchCV, train_test_split
import pandas as pd
import pickle

# ============================
# 🔥 LOAD YOUR DATA HERE (IMPORTANT: Edit this section)
# ============================

# ---------------- Option 1: CSV File (Most Common) ----------------
df = pd.read_csv('data.csv')                    # ← CHANGE THIS to your file name
X = df.drop('target', axis=1)                   # ← CHANGE 'target' to your target column name
y = df['target']                                # ← CHANGE 'target' to your target column name

# ---------------- Option 2: If you have pickle data ----------------
# with open('your_data.pkl', 'rb') as f:
#     data = pickle.load(f)
# X = data['X']      # adjust according to your file structure
# y = data['y']

# Split the data
X_train, X_test, y_train, y_test = train_test_split(X, y, test_size=0.2, random_state=42)

# ============================
# LightGBM Hyperparameter Tuning
# ============================
param_grid = {
    'n_estimators': [300, 500, 800, 1000],
    'max_depth': [4, 6, 8, 10, -1],
    'learning_rate': [0.01, 0.05, 0.08, 0.1],
    'num_leaves': [31, 63, 127, 255],
    'min_child_samples': [5, 10, 20, 30],
    'subsample': [0.7, 0.8, 0.9, 1.0],
    'colsample_bytree': [0.7, 0.8, 0.9, 1.0],
    'reg_alpha': [0, 0.1, 0.5, 1.0],
    'reg_lambda': [0, 0.1, 0.5, 1.0]
}

lgb_model = lgb.LGBMClassifier(
    objective='binary',
    metric='auc',
    random_state=42,
    n_jobs=-1,
    verbose=-1
)

random_search = RandomizedSearchCV(
    estimator=lgb_model,
    param_distributions=param_grid,
    n_iter=40,
    scoring='roc_auc',
    cv=5,
    verbose=2,
    random_state=42,
    n_jobs=-1
)

print("🚀 Starting LightGBM hyperparameter tuning...")
random_search.fit(X_train, y_train)

print("\n✅ Best parameters found:")
print(random_search.best_params_)

print("\nBest AUC score:", random_search.best_score_)

# Save the best model
with open('best_lightgbm_model.pkl', 'wb') as f:
    pickle.dump(random_search.best_estimator_, f)

print("\n🎉 Best model saved as 'best_lightgbm_model.pkl'")