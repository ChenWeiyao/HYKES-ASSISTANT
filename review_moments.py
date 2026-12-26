"""从客户端已核对过结算的累计战绩中挑出两个互不重叠的时段。"""
from __future__ import annotations


def _clock(seconds):
    return f"{seconds // 60:02d}:{seconds % 60:02d}"


def highlights(frames) -> list[tuple[str, str]]:
    """每三帧约三分钟。只有终局战绩、缺帧或计数回退时不推算中间表现。"""
    if not frames or len(frames) < 2:
        return []
    samples = []
    for frame in frames:
        row = tuple(frame.get(k) for k in ("time", "kills", "deaths", "assists"))
        if not all(type(n) is int and n >= 0 for n in row):
            return []
        if samples:
            prev = samples[-1]
            if not 0 < row[0] - prev[0] <= 65 or any(a < b for a, b in zip(row[1:], prev[1:])):
                return []
        elif row[0] != 0:
            return []
        samples.append(row)

    windows = []
    width = min(3, len(samples) - 1)
    for start, end in zip(samples, samples[width:]):
        kills, deaths, assists = (a - b for a, b in zip(end[1:], start[1:]))
        windows.append((start[0], end[0], kills + assists, deaths, kills, assists))

    result = []
    # 优先展示没有阵亡的配合时段。只比较实际参与击杀次数，不推断团战胜负。
    active = max((w for w in windows if w[2] >= 3),
                 key=lambda w: (w[3] == 0, w[2], -w[3]), default=None)
    if active:
        start, end, total, deaths, kills, assists = active
        survival = f"阵亡 {deaths} 次" if deaths else "没有阵亡"
        result.append((f"{_clock(start)} – {_clock(end)}   参与 {total} 次击杀",
                       f"{kills} 次击杀、{assists} 次助攻，期间{survival}。"
                       "回顾这几次配合，留意你和队友出手的先后顺序。"))
        windows = [w for w in windows if w[1] <= start or w[0] >= end]

    costly = max((w for w in windows if w[3] >= 2),
                 key=lambda w: (w[3], -w[2], w[1]), default=None)
    if costly:
        start, end, _, deaths, kills, assists = costly
        result.append((f"{_clock(start)} – {_clock(end)}   阵亡 {deaths} 次",
                       f"同期 {kills} 次击杀、{assists} 次助攻。"
                       "可以逐次看阵亡前队友能否跟上，以及交完技能后还有没有退路。"))
    return result
