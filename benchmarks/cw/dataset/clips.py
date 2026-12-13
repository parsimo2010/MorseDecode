"""Build the labeled and withheld off-air extracts, checking every original PCM digest."""

import argparse
import hashlib
import io
import json
import wave
from collections import Counter
from pathlib import Path

import pyarrow as pa

from windows import ACCEPTED, HOSTED, REVIEW, Shards, inventory, lines, numbers, read, sha, write

CW=REVIEW.parent.parent
FIELDS=pa.schema([
    ("clip_id",pa.string()),("part",pa.string()),("source_id",pa.string()),("split",pa.string()),
    ("render_id",pa.string()),("render_sha256",pa.string()),("pack",pa.string()),("window_id",pa.string()),
    ("stream",pa.int32()),("start_s",pa.float64()),("end_s",pa.float64()),
    ("start_frame",pa.int32()),("end_frame",pa.int32()),("sample_rate",pa.int32()),
    ("offset_hz",pa.float64()),("rf_hz",pa.float64()),("af_hz",pa.float64()),("tone_hz",pa.float64()),
    ("filter_hz",pa.float64()),("character_wpm",pa.float64()),("snr_250hz_db",pa.float64()),
    ("status",pa.string()),("verified",pa.bool_()),("text",pa.string()),("proposed_text",pa.string()),
    ("usage",pa.string()),("channel_json",pa.string()),("measurements_json",pa.string()),
    ("annotations_json",pa.string()),("evidence_json",pa.string()),("guide_json",pa.string()),
    ("pcm_sha256",pa.string()),("wav_bytes",pa.binary()),("distributed",pa.bool_()),
])


def compact(obj):
    if obj is None:
        return None
    return json.dumps(obj,separators=(",",":"),allow_nan=False,ensure_ascii=False)


def records(part,file):
    if part=="original":
        for row in read(file)["recordings"]:
            for clip in row["clips"]:
                yield row,clip,None
        return
    auth=read(ACCEPTED/(part+"-lock.json"))
    path=ACCEPTED/(part+"-evidence.jsonl.gz")
    if sha(path)!=auth["evidence"] or sha(file)!=auth["catalog"]:
        raise ValueError("Changed review evidence "+part)
    clips=((r,c) for r in lines(file) for c in r["clips"])
    for (r,c),e in zip(clips,lines(path),strict=True):
        if (c["id"],c["pcm_sha256"],[c["start_frame"],c["end_frame"]])!=(e["id"],e["pcm_sha256"],e["bounds"]):
            raise ValueError("Inconsistent keying evidence "+c["id"])
        yield r,c,e


def get_wav(c,include):
    path=CW/"audio"/(c["id"]+".wav")
    wav=path.read_bytes()
    with wave.open(io.BytesIO(wav)) as f:
        n=c["end_frame"]-c["start_frame"]
        if (f.getnframes(),f.getframerate(),f.getnchannels(),f.getsampwidth())!=(n,8000,1,2):
            raise ValueError("Wrong PCM format or extent "+c["id"])
        pcm=f.readframes(n)
        if len(pcm)!=n*2 or hashlib.sha256(pcm).hexdigest()!=c["pcm_sha256"]:
            raise ValueError("Clip audio changed "+c["id"])
    return wav if include else None


def item(part,r,c,e,srcs,blocked):
    ch=r.get("channel",{})
    start=ch.get("render_start_capture_seconds",0)
    src=ch.get("capture_sha256",r["sha256"])
    if r["id"]=="freesound-165450-offair-qrn":
        src=next(k for k,v in srcs.items() if v["file"]=="freesound-165450-offair.wav")
    source=srcs[src]
    pack=ch.get("survey")
    hosted=pack in HOSTED
    if hosted!=("original_sha256" in source):
        raise ValueError("Inconsistent source distribution "+src)
    if not start and ch and "render_start_capture_seconds" not in ch:
        if ch.get("method")!="morsedecode-wideband-v1" or abs(r["frames"]/8000-source["frames"]/source["rate"])>.001:
            raise ValueError("Unknown original time "+r["id"])
    a,b=c["start_frame"],c["end_frame"]
    if r["sample_rate"]!=8000 or not (0<=a<b<=r["frames"]):
        raise ValueError("Invalid time range")
    t0,t1=start+a/8000,start+b/8000
    if t0<0 or t1>source["frames"]/source["rate"]+.001:
        raise ValueError("Outside recording "+r["id"])
    split=ch.get("split")
    if not split:
        (partition,)=source["partition"]
        split=partition[2]
    offset=ch.get("offset_hz")
    if offset is None and "rf_hz" in ch and source.get("center_hz") is not None:
        offset=ch["rf_hz"]-source["center_hz"]
    rf,af=numbers(source,offset)
    m=c.get("measurements",{})
    decision=blocked.pop(c["id"],None)
    if decision and (decision["text"],decision["pcm_sha256"],decision["part"])!=(c["text"],c["pcm_sha256"],part):
        raise ValueError("Inconsistent withhold decision")
    verified=not decision and bool(c["text"].strip())
    state=decision["decision"] if decision else ("verified" if verified else "untranscribed")
    data=get_wav(c,not hosted)
    annotations={k:c.get(k,r.get(k)) for k in ("activity","activity_context","conditions","sending_style","audio_notes")}
    return dict(clip_id=c["id"],part=part,source_id=src,split=split,render_id=r["id"],render_sha256=r["sha256"],
                pack=pack,window_id=ch.get("review_id"),stream=ch.get("stream",0),start_s=t0,end_s=t1,
                start_frame=a,end_frame=b,sample_rate=8000,offset_hz=offset,rf_hz=ch.get("rf_hz",rf),af_hz=af,
                tone_hz=m.get("tone_hz",ch.get("tone_hz")),filter_hz=ch.get("filter_hz"),
                character_wpm=m.get("character_wpm"),snr_250hz_db=m.get("snr_250hz_db"),status=state,verified=verified,
                text=c["text"] if verified else None,proposed_text=None if verified else c["text"] or None,
                usage=r["usage"],channel_json=compact(ch),measurements_json=compact(m),annotations_json=compact(annotations),
                evidence_json=compact(e),guide_json=compact(e["guide"] if e else None),
                pcm_sha256=c["pcm_sha256"],wav_bytes=data,distributed=not hosted)


def part_rows(entry,part,srcs,withheld,out,cache):
    blocked={k:v for k,v in withheld.items() if v["part"]==part}
    path=CW/entry["path"]
    code=hashlib.sha256(path.read_bytes().replace(b"\r\n",b"\n")).hexdigest() if part=="original" else sha(path)
    if code!=entry["sha256"]:
        raise ValueError("Changed input "+part)
    signature=hashlib.sha256(compact([sha(Path(__file__)),entry,blocked]).encode()).hexdigest()
    state=cache/"clips"/(part+".json")
    if state.exists():
        previous=read(state)
        if previous["inputs"]==signature and all((out/f["path"]).stat().st_size==f["bytes"] for f in previous["assets"]):
            return previous
    sink=Shards(out/"clips",FIELDS,limit=16000,max_bytes=215_000_000,prefix=part+"__")
    states=Counter()
    seen=set()
    rendered=set()
    for r,c,e in records(part,path):
        if c["id"] in seen:
            raise ValueError("Duplicate clip")
        seen.add(c["id"])
        rendered.add(r["id"])
        v=item(part,r,c,e,srcs,blocked)
        states[v["status"]]+=1
        sink.add(v,len(v["wav_bytes"] or b""))
    if blocked or len(seen)!=entry["clips"] or len(rendered)!=entry["recordings"]:
        raise ValueError(f"Catalog mismatch {part}, {len(seen)} clips, {len(rendered)} renders, {len(blocked)} extra withheld")
    data=dict(**sink.finish(),inputs=signature,states=states,renderings=len(rendered))
    write(state,data)
    return data


def build(out,cache):
    source=CW/"expanded-sources.json"
    lookup=read(source)
    skip=lookup["withhold"]
    path=CW/skip["path"]
    if sha(path)!=skip["sha256"]:
        raise ValueError("Withhold ledger differs")
    excluded={r["id"]:r for r in read(path)["clips"]}
    srcs=inventory()
    result={}
    for entry in lookup["parts"]:
        name="original" if entry["format"]=="json" else Path(entry["path"]).name.removesuffix("-catalog.jsonl.gz")
        if name in result:
            raise ValueError("Duplicate manifest entry")
        data=part_rows(entry,name,srcs,excluded,out,cache)
        print(name,data["counts"],data["states"],flush=True)
        result[name]=data
    if len(excluded)!=skip["clips"] or sum(sum(v["counts"].values())-v["states"].get("verified",0)
                                         for v in result.values())!=len(excluded):
        raise ValueError("Missing or surplus withheld decisions")
    if lookup!=read(source):
        raise ValueError("Input index updated during processing, rerun")
    write(out/"manifests/expanded-sources.json",lookup)
    write(out/"manifests/withhold.json",read(path))
    write(out/"manifests/clips.json",result)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("out",type=Path)
    p.add_argument("cache",type=Path)
    a=p.parse_args()
    build(a.out,a.cache)
