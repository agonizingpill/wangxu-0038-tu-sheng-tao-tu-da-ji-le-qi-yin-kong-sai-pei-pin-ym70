"""Recover the fundamental tuning curve despite distorted overtone peaks."""
import numpy as np
from sklearn.linear_model import HuberRegressor

from core.errors import DomainError


def features(depth, harmonic):
    return [depth/5, (depth/5)**2, int(harmonic==2), int(harmonic==3)]


def fit(probes, target):
    depths = sorted({row["depth_mm"] for row in probes})
    if len(depths) < 6 or depths[-1]-depths[0] < 2:
        raise DomainError(409, "At least six distinct depths spanning two millimeters are needed")
    X, y = zip(*[(features(row["depth_mm"], harmonic), row[f"f{harmonic}"]/harmonic)
                 for row in probes for harmonic in range(1, 4)], strict=True)
    model = HuberRegressor(epsilon=1.35, alpha=.003, max_iter=1000).fit(X,y)
    grid = np.linspace(depths[0], depths[-1], 1601)
    predicted = model.predict([features(depth, 1) for depth in grid])
    selected = int(np.argmin(np.abs(predicted-target)))
    return round(float(grid[selected]), 2), float(predicted[selected]), {
        "outlier_peaks": int(model.outliers_.sum()), "probe_count": len(probes),
        "coefficients": model.coef_.tolist(), "depth_range": [depths[0], depths[-1]],
    }
