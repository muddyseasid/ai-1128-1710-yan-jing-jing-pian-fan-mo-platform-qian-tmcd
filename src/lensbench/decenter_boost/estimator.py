from sklearn.ensemble import GradientBoostingRegressor


def fit_decentration_estimate_estimator(features, fitting_inspection_outcomes):
    if features.ndim != 2 or len(features) != len(fitting_inspection_outcomes):
        raise ValueError('misaligned_training_rows')
    decentration_estimate_estimator = GradientBoostingRegressor(n_estimators=65, max_depth=2, min_samples_leaf=5, random_state=43)
    decentration_estimate_estimator.fit(features, fitting_inspection_outcomes)
    return decentration_estimate_estimator
