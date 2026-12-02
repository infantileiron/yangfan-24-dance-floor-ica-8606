from random import Random

MIXING = ((1.2, 0.55), (0.7, 1.35), (-0.65, 0.5), (0.3, -0.75))


def demo_rows():
    rng = Random(241129)
    rows = []
    for split, tag, count in (("参考", "T", 240), ("留出", "H", 64), ("待处理", "P", 6)):
        for idx in range(count):
            if tag == "P":
                left, right = [(4, 0.2), (3.1, 3.3), (0.1, 0.4), (0.1, 4.2), (2.2, 0.4), (0.5, 1.9)][idx]
            else:
                left = rng.choice((-1, 1)) * min(7, rng.expovariate(0.65))
                right = rng.choice((-1, 1)) * min(7, rng.expovariate(0.85))
            row = {"sample_id": f"TX-{tag}{idx + 1:02d}", "split": split,
                   "left_ref": left if tag != "P" else None, "right_ref": right if tag != "P" else None}
            for channel, (a, b) in enumerate(MIXING, 1):
                row[f"bridge_{channel}"] = round(a * left + b * right + rng.gauss(0, 0.025), 4)
            rows.append(row)
    return rows
