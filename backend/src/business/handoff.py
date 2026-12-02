def classify(sample, left, right, threshold):
    left_active, right_active = left >= threshold, right >= threshold
    names = {(True, True): "双区触发", (True, False): "左区触发",
             (False, True): "右区触发", (False, False): "静默"}
    return {"sample_id": sample, "left_force": round(float(left), 4),
            "right_force": round(float(right), 4), "peak": round(float(max(left, right)), 4),
            "decision": names[left_active, right_active]}


def project_handoff(result):
    rows = sorted(result["rows"], key=lambda row: row["sample_id"])
    channels = {
        "舞台左": [row["sample_id"] for row in rows if row["decision"] in ("左区触发", "双区触发")],
        "舞台右": [row["sample_id"] for row in rows if row["decision"] in ("右区触发", "双区触发")],
    }
    return {"rows": rows, "sound_channels": channels,
            "mute_cues": [row["sample_id"] for row in rows if row["decision"] == "静默"]}
