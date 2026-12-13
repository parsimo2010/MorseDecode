"""Additional direct readings on anonymous off-air clips after the main blind pass."""

import argparse
import hashlib
import json
import wave
from collections import Counter
from pathlib import Path

from .coverage import read_line
from .publish import write
from .survey import ROOT, digest, save_wave

LEDGERS = {
    "spot17": {
        "gg": "1a58e578e0af468f0c964f2dd414f8a0a6337f03e89e5fa5be14e515267b57b7",
        "hh": "b94a45b522e2e57ee8e057782b7df5cf2c5faccb3bfa72d59fb5f7802fdfaaf8",
    },
    "spot16": {
        "ee": "f4ff1ceb209fc0c08d3f56c2efe5288cebfabb7768a23f7ed10c95c96b048271",
        "ff": "346c1f0ed062a4c04cfc957db08e9820fcd2d8b0b3670c84064005112196cd32",
    },
    "spot15": {
        "cc": "e5d400bf7172bd16c009d6bcfa3a37a8ca77cc8831e5ed366dc8ca865836eaf3",
        "dd": "a731a143d89c127205fbd2ae28005bc8800fd4bb32d4915bad634aa538c1329d",
    },
    "spot14": {
        "aa": "b7cc6e0e324df18064f60f29d6247d6895a2bceeefedc0c7f087d1929593b75a",
        "bb": "5e4ac43a4f0e7cbf983f0558d26942d024372f3992aa3904d9a6e0b9d3885001",
    },
    "spot13": {
        "0": "3894a1843275c8b5eba674a9219a346edf51f45787d433976a0f195577acab41",
        "9": "b8fbb59d74cbc1089aa94917829df23072ebb0d51022cf5f72765d067348e5c5",
    },
    "spot12": {
        "7": "869907219b9cc584eb9864c49bf41ae85bc84adb4231e8b7cdebcd4fcb16c4e0",
        "8": "bf05cebcedfb63149cff23f5da239f1daf81e022c63a25d51e58e3f92bae67ba",
    },
    "spot11": {
        "5": "b3c2f9db960f2970cd2a794fd9151abc1f2937092c5e053eae5b6931b24f6ec1",
        "6": "e48c13b6b53ac5646498caaf2c95df9b9389b5a9cf547472bfe539f0c4df2827",
    },
    "spot10": {
        "3": "6463c5517274713016bff4f1d35197f9ea78d3bf726d8328938cafbde5533599",
        "4": "b0d34b52cb413d6d464bc3e5eac07a5d753531160fc76112458e739ce6ab005e",
    },
    "spot9": {
        "1": "9266d2ac5818d87ea9522b61ba4a1b04bd17a5cb4be8e04f15b1c21783fb1a03",
        "2": "f8be83cf50b4ec12431aecd4c0ab368780c3e7cdbbd16e12615574daface43a6",
    },
    "spot8": {
        "w": "fd39326c1e8e80b0b9fce952cb0aada406511188ddc9e2dd71f9bf0bd5cc1afb",
        "x": "6820fb5a2764b3e106965859b6f5a33323969938f5b7b7f5a0d3d1bedf8f2814",
    },
    "spot7": {
        "u": "62a9c2788b51d33e502bfb406d0fe686591822f64a0f075b62c9a38fe2e5fb09",
        "v": "6bd8657fb9874f5d2ac8aaa871d0891180929c4257d00f2098b7f54d691fefd6",
    },
    "spot6": {
        "s": "b4e08110ba94e30a9ffb06e46e5ec77e44cd445a11857815f8992e3501012ce2",
        "t": "ecaed0b53cb19e103535748a6faac8fe5ac11c52468d9f53517b4381f88afc6f",
    },
    "spot4": {
        "m": "fc3d9ba4a0bdeea43ecefa0d59062fbe7b65603484dc309b2dfccc9bbffc979a",
        "n": "33c5698e1d7e0b5851a46bb81af66350c5e1d84672c638113bf2b4cdebad5178",
    },
    "spot5": {
        "q": "90c0900356b4d9b2d340c47b56338bcd0d1d3ac1145006207be4ff591ca6b8a2",
        "r": "724e2a0aa1eca4c1af088f659b9bdf4bee3f297810ff522af6b7b3b7a8070f99",
    },
}

KEYS = {
    "spot17": "00e927401667c0dc2902407b7a50047eed7c755382bba92ab8c22a77fb2ff148",
    "spot16": "b5016aeff61638b27740016270577c3b4f299d8866634dcdb7cb5fd3f57988f4",
    "spot15": "a2e9b79c21d29d5ec6b5ecdfa8d0ca7b503037a58adbe606e744eedff1d26feb",
    "spot14": "e347575fa667a0f18bda79727682977fb84632065020d085768bfa46a83e6353",
    "spot13": "2fc32e044043403f4714add8930053d7de455e1b20d2c18c17c0faf6d23cd75c",
    "spot12": "27ed3aab068a1acf3f9d38b2c3d8ef00a8d7b98eac9e73195ebb4c78fb41d605",
    "spot11": "2e764829d33861669b0bdf5c52eed1aed38c6c5f53b644813fcda2d8dfc94c0c",
    "spot10": "a9d0c2c973fd097bb84922abc76988a149da1fb6c9dad761b3a59fbb739382ef",
    "spot9": "622d10eb7ffc539e21a32fe71ff6eb364f831dae0b97689096dc148487d9cc47",
    "spot8": "be2f3a80f6ccdd6b3d4152714d128f4a911ea6942f42d83b295317565d7e62d1",
    "spot7": "da71b597f479c2ebe2fb350f692603ef23f41b667b6eb4bc2c48c4f5f334aa49",
    "spot6": "8938130939b9136505ba67c74e2bc93a4a8d7aa108df43c003cd16293665655d",
    "spot4": "eef75993825386274061e40446c1d6ad89d9a38dd847c2181c9ccf7e6c793b06",
    "spot5": "bef17684bb292ee45335cabcbb2352f0b80bd303159ba9c4792ed60439dc1e49",
}

REASONS = {
    "r12-3a730cf79936a6626946": "The possible 421 to 480 ms dot barely clears local noise. Without it the leading R becomes A. A later pulse has the opposite carrier phase.",
    "r12-9e034e8260b814850306": "Both readers place a word break at a 445 ms pause. The nearby unit gaps are about 90 ms. A stretched letter gap is also plausible.",
    "r12-4ff950bd21f5972942b3": "With 42 ms units and nearby interference, the readers disagree on a word break after the 221 ms pause.",
    "r12-638e2c7050e1f5a69505": "The first break is only 68 ms against a 55 ms unit. Both readers tentatively split the first five elements as D A. The joined pattern would be BT.",
    "r12-022881c71c57989130cc": "Both readers found contiguous frequency hops around 638, 659, 680 and 700 Hz. Power in the apparent gaps moves between tones. Exclude as alternate modulation.",
    "r12-c5350bb5b684635e7dee": "The 910 ms pause after the first dot is 5.7 units. Both readers prefer a space and one also allows a long interletter gap.",
    "r12-1dc31773dd4b55006431": "Both readers propose a word boundary at 827 to 830 ms, just over five units. Both also allow a long letter gap.",
    "r12-210282bb0c09a2c8c906": "Both readers find a word space. The 830 to 840 ms break is nearly seven units against 120 ms internal gaps. Withhold the joined reading.",
    "r12-84a6a7212060e529b7d8": "A weak fourth peak near 290 ms could be noise on a dot tail, a separate tap, or part of a disrupted longer mark.",
    "r12-7ed7913b9541023f828c": "The second apparent hold dips near 390 ms and the weak pulse around 550 ms may belong inside a gap. Distinct opening groups remain plausible.",
    "r12-e4ffb0f2bf1339f252ea": "Residual phase alignment near 855 to 893 ms makes a single dash and a pair of dots difficult to distinguish. This changes the second symbol.",
    "r12-648c5ddfa80056522387": "Faint taps at 1025 and 1170 ms change two possible groups and the 181 ms pause does not resolve the word boundary.",
    "r12-397703b804a368eba72a": "Both observers identify complementary 500 and 700 Hz switching at 10 ms boundaries including the short holes. Withhold as probable FSK.",
    "r12-1084a8bb829aaf5dd19a": "Both readings find a six-unit pause between the digit and four dots, supporting a word break absent from the initial text.",
    "r12-bf595577580bfdfb540d": "Three short taps versus a null across a longer dash change the second group. The separator and BT share a code, but Q is also proposed.",
    "r12-885bc6eff3b8a11c10f6": "An ambiguous tap near 230 ms fills the second slot of a five-dot group. Its phase reverses so neither interpretation is reliable.",
    "r12-ed18853c4fb26e58e51f": "Weak aligned tap at 305 ms may complete a G after the two long marks. The word split depends on its inclusion.",
    "r12-13ef904df651bc5b17aa": "Both direct copies hear separate weak rises through the first group where the longer interpretation would require one sustained mark. A brief depression at 785 to 825 ms and a possible split near 1725 ms leave both groups uncertain.",
    "r12-9afced4192e76692c680": "A 200 ms break after the first 37 ms mark measures about 5.5 units. Both rechecks favor a word break and one flags ambiguity.",
    "r12-cc0db82e1a2c18ac5af6": "The 569–654 ms hold stays in phase at 700 Hz across a brief dip once the 642–645 Hz interference is separated. Both rechecks favor a single long mark where the initial copy split it.",
    "r12-b2a282d86a04b75ad9a7": "An 82–83 ms gap among 48–50 ms units permits either four longs followed by a short, or two groups. Both rechecks flag the boundary.",
    "r12-0d29a3677d4e2701f0ca": "The release around 420 ms at a local unit near 86 ms could mark a word break or a stretched letter gap. Both new readers flag the ambiguity.",
    "r12-b2676e885df9be8fb1ad": "The two uncertain releases near 342 and 448 ms are both long at a 67 ms unit. Both new readers favor an internal space.",
    "r12-85ede0d9bca463175d4e": "700 and 900 Hz alternate on a 10 ms grid. Apparent strokes of 21, 10, 51, 10, 40 and 40 ms do not establish a reliable Morse symbol.",
    "r12-46e655cfd27c68bc4aae": "Complementary 500 and 700 Hz energy through the apparent 10 ms releases. The initial 21 ms pulse and repeated switching do not establish Morse.",
    "r12-8573db80cd697c3e6f44": "Five taps precede a 311–320 ms gap near five nominal units. The readers differ on the word boundary.",
    "r12-d7b407cc3de951577bfb": "After separating 750 Hz interference, both rechecks detect possible phase-consistent energy at 700 Hz from 360 to 400 ms inside the proposed word gap. Withhold the passage.",
    "r12-77aa35a2c5cab3398507": "A possible extra short at 900 ms after a 633 to 834 ms hold changes the second letter. The phase is ambiguous through the fade.",
    "r12-e5a50eb31e8ca72028d1": "Reader estimates diverge on the second group. One sees a short rather than a long after the pulse at 519 ms. The onsets at about 588 and 658 ms lie beside 646 Hz interference.",
    "r12-645ccd3a459c7f820a8a": "Both readers hear a joined BT separator and transcribe it as equals. The acoustic readings agree but the literal strings differ. Retain the exact-string rule.",
    "r12-bf1e295c17553536017a": "The 186 ms pause lies between 137 and 267 ms breaks. The readers disagree about the extra space.",
    "r12-3cbd176a73fe0c41069d": "Both extra readers hear shorter boundaries at about 145 ms and one much longer break at 230 ms.",
    "r12-cdd1e53a492a4a2257cb": "The rests span 220 to 543 ms on a 22 ms clock. The readers disagree about whether all four separate words.",
    "r12-e6e36cb248ae9e92968e": "The second group is the same joined BT sign in both notations. Both readers flag the space before it as ambiguous.",
    "r12-d1f71f360eca44e97d2d": "The initial short is followed by 444 ms of quiet. The 191 ms key-down and sudden last level change contradict a stable cadence.",
    "r12-beef8e1e54c1a7cce5a2": "A nearby image preserves a possible short through the target dropout and the 420 ms pause has uncertain status.",
    "r12-13cf8a795f39ca875d2e": "The two readers disagree within a broad fade around three seconds. The low image and the upper trace have unequal clarity.",
    "r12-70f1c1625ec6e65b60eb": "Both extra readers trace the 700 Hz phase through the final level dip next to a keyed 609 Hz signal. Three long marks conflict with the proposed final group.",
    "r12-c4a9ff3c01015fdbc400": "Both extra readers hear a word break across 150 ms on a roughly 21 ms clock. A strong adjacent tone obscures a possible additional short.",
    "r12-e312c4962acc9f6f2f3a": "At about 47 ms per unit, fading makes it hard to establish whether the early peaks in the last group are separate.",
    "r12-feb078837fa9b8f2807f": "Breaks near 200 ms fall between clear letter and word rests. The readers disagree on three such spaces.",
    "r12-b606b3556f66420e2453": "Two longer holds after the pause are plausible. The first coincides with much louder modulation, so sender identity and length are doubtful.",
    "r12-ad00ec46ec1003a251bb": "A nearby 646 Hz carrier and a very weak fourth short near 280 ms leave the count and the gap after three shorts unresolved.",
    "r12-5ef24bae942879e42fff": "Both new readers hear a single 130 ms mark followed by a dot, with continuous phase through the dip near 260 ms. That supports N where the initial readers split the long into two short marks. Withhold the conflicting copy.",
    "r12-024ad852d040b1449198": "The 240 to 260 ms pause after Q is intermediate between the letter and word durations for 56 ms dots. A brief opposite-phase spike prevents a clean boundary decision.",
    "r12-8f9486cdc5e9e27c9332": "The disputed short near 310 ms is roughly 13 dB below the clearer marks. Its presence would join two characters. Nearby 589 Hz traffic impairs the measurement.",
    "r12-123df77796d5c3ef8589": "Two short marks or a faded dash at 364–506 ms. The valley persists at 41–50% of flank amplitude with phase continuity. Neither reader resolves BK versus KK.",
    "r12-330b43eab1ba6550ed6f": "A possible 132–176 ms dot would join ER into ...-. Both readers report too little evidence for deciding.",
    "r12-cab9677635e31ee88b86": "The opening 41–89 ms burst fits a dot in duration but disagrees in phase with the following keying. Both EE2 and E2 are possible.",
    "r12-104cf516fe408eb522db": "Six dashes in two clear groups. The final 247 ms pause falls between typical letter and word lengths. Both readers flag this gap.",
}


def question(folder, tag, dest=None, selected=None):
    lock = json.loads((folder / "lock.json").read_bytes())
    catalog = folder / "catalog.jsonl.gz"
    if digest(catalog) != lock["catalog"]:
        raise ValueError("Catalog changed")
    if dest:
        dest.mkdir(parents=True, exist_ok=False)
    answers = {}
    for r in read_line(catalog):
        split = r["channel"]["split"]
        for c in r["clips"]:
            if selected is not None and c["id"] not in selected:
                continue
            with wave.open(str(folder / "audio" / (c["id"] + ".wav")), "rb") as f:
                if (f.getnchannels(), f.getsampwidth(), f.getframerate()) != (1, 2, 8000):
                    raise ValueError("Unexpected audio")
                raw = f.readframes(f.getnframes())
            if hashlib.sha256(raw).hexdigest() != c["pcm_sha256"]:
                raise ValueError("PCM changed")
            name = hashlib.sha256(b"8000/2/" + raw).hexdigest()
            if name in answers:
                raise ValueError("Repeated copy")
            if dest:
                save_wave(dest / (name + ".wav"), raw)
            answers[name] = dict(
                id=c["id"], part=tag, split=split, text=c["text"], pcm_sha256=c["pcm_sha256"]
            )
    if not answers or (selected is not None and len(answers) != len(set(selected))):
        raise ValueError("Incomplete direct sample")
    return answers


def selection(answers, tag):
    key = hashlib.sha256(json.dumps(answers, sort_keys=True).encode()).hexdigest()
    return dict(part=tag, count=len(answers), ids=sorted(answers), key=key)


def outcome(row, left, right):
    if not left["evidence"].strip() or not right["evidence"].strip():
        raise ValueError("No physical evidence")
    if not row["text"] == left["text"] == right["text"]:
        return "disputed", REASONS[row["id"]]
    if left["ok"] is not True or right["ok"] is not True:
        return (
            "uncertain",
            "Literal readings agree but at least one reader marks an unresolved physical ambiguity.",
        )
    return "confirmed", "Both readers support the exact keyed string including all internal spaces."


def adjudicate(stage, answers, spec, prior):
    path = ROOT / stage
    previous = ROOT / prior / "withhold.json"
    if KEYS[stage] != spec["key"]:
        raise ValueError("Changed audio or key")
    copies = []
    for label, sha in LEDGERS[stage].items():
        ledger = path / (label + ".jsonl")
        if digest(ledger) != sha:
            raise ValueError("Changed reader ledger")
        rows = list(map(json.loads, ledger.read_bytes().splitlines()))
        lookup = {r["id"]: r for r in rows}
        if len(rows) != len(answers) or answers.keys() != lookup.keys():
            raise ValueError("Missing or repeated answer")
        copies.append(lookup)
    if len(copies) != 2:
        raise ValueError("Need two reads")
    clips = json.loads(previous.read_bytes())["clips"]
    audit = []
    counts = Counter()
    for ident, row in sorted(answers.items()):
        a, b = (d[ident] for d in copies)
        decision, reason = outcome(row, a, b)
        counts[decision] += 1
        audit.append(
            dict(
                id=row["id"],
                anonymous=ident,
                part=row["part"],
                split=row["split"],
                initial=row["text"],
                first=a["text"],
                second=b["text"],
                decision=decision,
                reason=reason,
            )
        )
        if decision != "confirmed":
            clips.append(
                dict(
                    id=row["id"],
                    pcm_sha256=row["pcm_sha256"],
                    text=row["text"],
                    part=row["part"],
                    decision=decision,
                )
            )
    extra = {}
    if stage == "spot14":
        from .boundary_review import recompute

        challenge = ROOT / "boundaries/audit.json"
        result = recompute()
        if result != json.loads(challenge.read_bytes()):
            raise ValueError("Changed word boundary or pulse evidence")
        clips.extend(result["clips"])
        extra["boundaries"] = dict(excluded=len(result["clips"]), sha256=digest(challenge))
    if stage == "spot11":
        from .modulation_decisions import adjudicated

        challenge = ROOT / "accepted" / "external-interference.json"
        result = adjudicated(ROOT / "accepted")
        if result != json.loads(challenge.read_bytes()):
            raise ValueError("Changed interference evidence")
        clips.extend(result["clips"])
        extra["interference"] = dict(excluded=len(result["clips"]), sha256=digest(challenge))
    if len({c["id"] for c in clips}) != len(clips):
        raise ValueError("Already withheld")
    write(
        path / "audit.json",
        dict(key=spec["key"], ledgers=LEDGERS[stage], counts=counts, clips=audit, **extra),
    )
    write(
        path / "withhold.json",
        dict(previous=digest(previous), audit=digest(path / "audit.json"), clips=clips),
    )
    print(counts, "cumulative exclusions", len(clips))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("tag")
    p.add_argument("folder", type=Path)
    p.add_argument("stage")
    p.add_argument("--out", type=Path)
    p.add_argument("--subset", type=Path)
    p.add_argument("--after", help="Previous completed stage, to adjudicate two sealed ledgers")
    a = p.parse_args()
    if a.out and a.after:
        p.error("Separate blinded pack preparation from opening the completed reads")
    selected = None if not a.subset else json.loads(a.subset.read_bytes())["clips"]
    answers = question(a.folder, a.tag, a.out, selected)
    spec = selection(answers, a.tag)
    stage = ROOT / a.stage
    if a.out:
        stage.mkdir(exist_ok=False)
        write(stage / "selection.json", spec)
    if json.loads((stage / "selection.json").read_bytes()) != spec:
        raise ValueError("Changed sample")
    print(spec["key"], len(answers), Counter(r["split"] for r in answers.values()))
    if a.after:
        adjudicate(a.stage, answers, spec, a.after)


if __name__ == "__main__":
    main()
