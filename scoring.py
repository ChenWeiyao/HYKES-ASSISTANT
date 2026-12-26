"""同一英雄、同一类选择的基础分。原始百分比保留给显示和复核。"""
import math

WIN_WEIGHT = .70
PRIOR_GAMES = 2500
WIN_SCALE = 8.0
_PICK_SCALE = 100 / math.log1p(100)


def valid_rate(value):
    return type(value) in (int, float) and 0 <= value <= 100


def sample_ok(row):
    n = row.get("n")
    return n is None or (type(n) in (int, float) and math.isfinite(n) and n >= 250)


def hero_baseline(hero, source):
    record = hero.get("records", {}).get(source) or {}
    win = record.get("win")
    if not valid_rate(win) or not sample_ok(record):
        win = hero.get("win")
    return win if valid_rate(win) else 50.


def weighted_score(row, base=50., win_weight=WIN_WEIGHT):
    """固定尺度使增删其他候选不改变两项相对得分。缺失项不贡献分数。"""
    if not sample_ok(row):
        return 0.
    win, pick, n = row.get("win"), row.get("pick"), row.get("n")
    score = 0.
    if valid_rate(win):
        # 先限制极端值的影响，再按场次向同源英雄基线收缩。未报场次只留弱信号。
        confidence = .1 if n is None else n / (n + PRIOR_GAMES)
        delta = win - (base if valid_rate(base) else 50.)
        score += win_weight * (50 + 50 * math.tanh(delta / WIN_SCALE) * confidence)
    if valid_rate(pick):
        # 选取率使用百分点。多选场景各项之和可以超过 100%，无需再归一到当前三张牌。
        score += (1 - win_weight) * math.log1p(pick) * _PICK_SCALE
    return score
