from datetime import datetime

TITLE = '眼镜镜片返磨台签'
MODEL_LABEL = '梯度提升回归'
TARGET_NAME = '装配偏心毫米'
CLASSIFIER = False
TARGET_MAX = 5
HIGH_FIRST = True
QUANTILE = None
EXPOSURE_LIMIT = 3.0
SIGNALS = (('decenter', '初检偏心/mm', 0.0, 5.0), ('edge_mm', '边厚余量/mm', 0.5, 6.0), ('sphere_abs', '球镜绝对值/D', 0.0, 11.0))
COHORTS = ('树脂单光', '渐进片', '薄型高折射')
CROSS_FIELDS = (0, 1)
MIN_GROUP = 6
CHANNELS = ('返磨夹位', '对片架', '镜架复核位')
CHANNEL_LIMITS = (8, 7, 9)
CAPACITY_LABEL = '返磨夹位'
AREA_LIMIT = 2
MAX_AREA_SHARES = {}
DEFAULT_BUDGET = 18
HISTORIC_SNAPSHOT_HOURS = 2
URGENT_PRIORITY = 8
EDGE_MARGIN_FLOOR = .65
EMBARGO_HOURS = 48
VALIDATION_START = datetime.fromisoformat('2026-09-16T00:00:00+00:00')
EVALUATION_END = datetime.fromisoformat('2026-10-10T00:00:00+00:00')
FREEZE = datetime.fromisoformat('2026-10-15T12:00:00+00:00')
