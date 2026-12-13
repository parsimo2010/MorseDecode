"""Rebuild frequency-domain exclusions from sealed blind and RF evidence."""

from .coverage import read_line
from .publish import write
from .resolve import load_json
from .survey import ROOT, digest


def rationale(channel, clip, complement, flags):
    # These are the reviewed instances, not a speed or frequency cutoff.
    sha = channel["capture_sha256"]
    key = clip["id"]
    wpm = clip["measurements"].get("character_wpm") or float("inf")
    if sha.startswith("f193b685") and wpm < 6 and -14619 <= channel["offset_hz"] <= -12947:
        return "Stepped multitone activity visible across apparent gaps on the full channel waterfall. One bin alone mimics very slow on-off keying."
    if (
        sha.startswith(("1bebb6b6", "91bbf913"))
        and key in complement
        and complement[key]["strongest"] < -0.8
        and 111 <= flags[key]["delta"] <= 113
    ):
        return "Strong complementary energy on a second frequency about 112 Hz above the candidate. Independent keying cannot be established."
    return None


def adjudicated(folder):
    name = "external"
    paths = {
        k: folder / (name + "-" + k + ".json") for k in ("lock", "screen", "complement", "modulation")
    }
    lock, screen, complement, modulation = (load_json(p) for p in paths.values())
    report = {k: digest(path) for k, path in paths.items()}
    catalog = folder / (name + "-catalog.jsonl.gz")
    if (
        digest(catalog) != lock["catalog"]
        or any(screen[k] != lock[k] for k in ("catalog", "evidence"))
        or complement["screen"] != report["screen"]
        or modulation["lock"] != report["lock"]
        or screen["checked"] != modulation["counts"]["checked"]
    ):
        raise ValueError("Missing or inconsistent RF screen")
    outcomes = {r["id"]: r for r in complement["flagged"]}
    flags = {r["id"]: r for r in screen["flags"]}
    if outcomes.keys() != flags.keys():
        raise ValueError("Unmatched complementary-tone inspection")
    clips = []
    checked = 0
    for r in read_line(catalog):
        channel = r["channel"]
        for clip in r["clips"]:
            checked += 1
            reason = rationale(channel, clip, outcomes, flags)
            if reason is None:
                continue
            clips.append(
                dict(
                    id=clip["id"],
                    text=clip["text"],
                    pcm_sha256=clip["pcm_sha256"],
                    part=name,
                    split=channel["split"],
                    decision="alternate-modulation",
                    reason=reason,
                )
            )
    if checked != screen["checked"] or len(clips) != 13:
        raise ValueError("Changed diagnostic sample")
    return dict(evidence=report, clips=clips)


if __name__ == "__main__":
    folder = ROOT / "accepted"
    result = adjudicated(folder)
    write(folder / "external-interference.json", result)
    print("RF exclusions", len(result["clips"]))
