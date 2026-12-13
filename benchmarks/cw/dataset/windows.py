"""Export clocks, carrier frequencies, decisions and anonymous readings for the full survey."""

import argparse
import gzip
import json
import shutil
import sqlite3
from collections import Counter,defaultdict
from contextlib import closing
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from pack_windows import HOSTED, PACKS, PER_PART, REVIEW, folder, identifiers, read, sha, write

ACCEPTED=REVIEW/"accepted"
SPLITS={"train":"train","valid":"validation","test":"test","guard":"guard","original_holdout":"original_holdout"}
TABLE=pa.schema([
    ("pack",pa.string()),("window_id",pa.string()),("source_id",pa.string()),("split",pa.string()),
    ("stream",pa.int32()),("method",pa.string()),("start_48k",pa.int64()),("end_48k",pa.int64()),
    ("core_start_48k",pa.int64()),("core_end_48k",pa.int64()),
    ("start_s",pa.float64()),("end_s",pa.float64()),("frames",pa.int32()),
    ("slice_center_hz",pa.int64()),("fft_seconds",pa.int32()),("receiver_bin",pa.int32()),
    ("filter_hz",pa.float64()),("offset_hz",pa.float64()),("rf_hz",pa.float64()),
    ("af_hz",pa.float64()),("gain",pa.float64()),("peak",pa.float64()),
    ("status",pa.string()),("verified_clips",pa.list_(pa.string())),("withheld_clips",pa.list_(pa.string())),
    ("attempt_a",pa.string()),("attempt_b",pa.string()),("audio_index",pa.string()),
    ("audio_part",pa.string()),("distributed",pa.bool_()),
])


def lines(path):
    with gzip.open(path,"rb") as f:
        for line in f:
            yield json.loads(line)


def numbers(r,offset):
    """Audio carriers and baseband offsets have different physical meanings."""
    if r["mode"]=="audio":
        return None,offset
    center=r.get("center_hz")
    return center+offset if center is not None and offset is not None else None,None


def read_paths(work,pack,side):
    return work/("reader-"+side)/((""if pack=="primary" else pack+"-")+"reads.jsonl.gz")


def observations(work,pack,ids,src):
    report=read(REVIEW/(pack+"-read-lock.json"))
    streams=[]
    allowed=set()
    if report.get("controls"):
        with (src/"controls.jsonl").open("rb")as f:
            allowed={json.loads(line)["id"] for line in f}
    for c,code in zip("ab",report["passes"],strict=True):
        path=read_paths(work,pack,c)
        if sha(path)!=code:
            raise ValueError("Unsealed attempt ledger")
        streams.append((r for r in lines(path) if r["id"] not in allowed))
    for j,(row,a,b) in enumerate(zip(ids,*streams,strict=True)):
        if a["id"]!=row or b["id"]!=row:
            raise ValueError("Mismatched anonymous observations")
        yield j,(a["text"],b["text"])


def links(names,blocked):
    counts=defaultdict(lambda: defaultdict(lambda:[[],[]]))
    for name in names:
        path=ACCEPTED/(name+"-catalog.jsonl.gz")
        if sha(path)!=read(ACCEPTED/(name+"-lock.json"))["catalog"]:
            raise ValueError("Changed survey catalog")
        for r in lines(path):
            ch=r["channel"]
            key=(ch["review_id"],ch["capture_sha256"],ch["stream"],ch["bounds_48k"][0],
                 ch["slice_center_hz"],ch["receiver_bin"])
            for c in r["clips"]:
                counts[ch["survey"]][key][int(c["id"] in blocked)].append(c["id"])
    return counts


class Shards:
    def __init__(self,base,schema,limit=32000,max_bytes=340_000_000,prefix=''):
        self.prefix=prefix
        self.base=base
        self.schema=schema
        self.limit=limit
        self.max_bytes=max_bytes
        self.sizes=Counter()
        self.counts=Counter()
        self.next_index=Counter()
        self.batches=defaultdict(list)
        self.assets=[]

    def add(self,row,size=0):
        split=row["split"]
        if split not in SPLITS:
            raise ValueError("Unknown partition "+str(split))
        self.batches[split].append(row)
        self.sizes[split]+=size
        self.counts[split]+=1
        if self.sizes[split]>=self.max_bytes or len(self.batches[split])>=self.limit:
            self.flush(split)

    def flush(self,split):
        batch=self.batches[split]
        if not batch:
            return
        n=self.next_index[split]
        path=self.base/SPLITS[split]/f"{self.prefix}{n:05d}.parquet"
        path.parent.mkdir(exist_ok=True,parents=True)
        table=pa.Table.from_pylist(batch,schema=self.schema)
        tmp=path.with_suffix(".partial")
        pq.write_table(table,tmp,compression="zstd",compression_level=3,row_group_size=min(len(batch),1024))
        if pq.ParquetFile(tmp).metadata.num_rows!=len(batch):
            raise ValueError("Incomplete table")
        tmp.replace(path)
        self.assets.append(dict(path=path.relative_to(self.base.parent).as_posix(),sha256=sha(path),
                                rows=len(batch),bytes=path.stat().st_size))
        self.next_index[split]+=1
        batch.clear()
        self.sizes[split]=0

    def finish(self):
        for k in self.batches:
            self.flush(k)
        expected={x["path"] for x in self.assets}
        actual={p.relative_to(self.base.parent).as_posix() for p in self.base.glob(f"*/{self.prefix}*.parquet")}
        if actual!=expected:
            raise ValueError("Unexpected or stale files in "+str(self.base))
        return dict(counts=self.counts,assets=self.assets)


def inventory():
    entries=[r for group in ("hdsdr","legacy","wide","noise","public","external") for r in read(REVIEW/(group+"-captures.json"))]
    sources={r["sha256"]:r for r in entries}
    if len(sources)!=98:
        raise ValueError("Capture inventory mismatch")
    return sources


def table(pack,work,other,srcs,counts,dest):
    directory=folder(pack,work,other)
    ids=identifiers(directory,pack)
    attempts=observations(work,pack,ids,directory)
    uri=(directory/"index.sqlite3").resolve().as_uri()+"?mode=ro"
    with closing(sqlite3.connect(uri,uri=True)) as db:
        db.row_factory=sqlite3.Row
        db.execute("PRAGMA cache_size=-250000")
        last=None
        size=0
        states=Counter()
        for row in db.execute("SELECT * FROM channels ORDER BY id"):
            r=dict(row)
            ident=r["id"]
            if last!=ident:
                j,(a,b)=next(attempts)
                last=ident
                if ids[j]!=ident:
                    raise ValueError("Wrong source order")
            src=srcs[r["source"]]
            center=r.get("center",0)
            stream=r.get("stream",0)
            t0,t1=r["first"],r["stop"]
            offset=center+r["k"]/r["n"]
            rf,af=numbers(src,offset)
            key=(ident,r["source"],stream,t0,center,r["k"])
            verified,uncertain=counts.pop(key,([],[]))
            state="verified intervals" if verified else "withheld" if uncertain else "unverified reading" if a or b else "untranscribed"
            states[state]+=1
            shard=f"{pack}/{j//PER_PART:05d}"
            hosted=pack in HOSTED
            dest.add(dict(pack=pack,window_id=ident,source_id=r["source"],split=r["split"],stream=stream,
                          method=r.get("search",pack),start_48k=t0,end_48k=t1,core_start_48k=r["lo"],core_end_48k=r["hi"],
                          start_s=t0/48000,end_s=t1/48000,frames=(t1-t0)//6,slice_center_hz=center,fft_seconds=r["n"],
                          receiver_bin=r["k"],filter_hz=r["width"],offset_hz=offset,rf_hz=rf,af_hz=af,gain=r["gain"],
                          peak=r["peak"],status=state,verified_clips=verified,withheld_clips=uncertain,attempt_a=a or None,
                          attempt_b=b or None,audio_index=None if hosted else f"window_index/{shard}.parquet",
                          audio_part=None if hosted else f"window_audio/{shard}.bin",distributed=not hosted))
            size+=1
        if counts or next(attempts,None) is not None or j+1!=len(ids):
            raise ValueError(f"Incomplete linkage {pack} {len(counts)}")
    print(pack,len(ids),size,states,flush=True)
    return dict(unique=len(ids),occurrences=size,states=states)


def copy_readings(work,out,packs):
    manifests={}
    for pack in packs:
        for lock in sorted(REVIEW.glob(pack+"*-read-lock.json")):
            meta=read(lock)
            if meta["survey"]!=pack:
                continue
            sides=meta.get("readers","ab")
            if len(sides)>2:
                continue
            target=out/"observations"/pack
            target.mkdir(parents=True,exist_ok=True)
            for side,expected in zip(sides,meta["passes"],strict=True):
                source=read_paths(work,pack,side)
                if sha(source)!=expected:
                    raise ValueError(f"Unsealed observations for {pack}/{side}")
                dst=target/(side+".jsonl.gz")
                if not dst.exists():
                    shutil.copyfile(source,dst)
                if sha(dst)!=expected:
                    raise ValueError("Corrupt observation copy")
                manifests[dst.relative_to(out).as_posix()]=expected
            if meta.get("controls"):
                ids=sorted(json.loads(l)["id"] for l in (folder(pack,work,None)/"controls.jsonl").read_bytes().splitlines())
                if len(ids)!=meta["controls"]:
                    raise ValueError("Unexpected control count")
                write(target/"exclude_controls.json",ids)
    write(out/"manifests/observations.json",manifests)
    print("blind ledgers",len(manifests),flush=True)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("work",type=Path)
    p.add_argument("other",type=Path)
    p.add_argument("out",type=Path)
    p.add_argument("withhold",type=Path)
    p.add_argument("names",nargs="+")
    p.add_argument("--attempts",action="store_true")
    p.add_argument("--packs",nargs="+",choices=PACKS,default=PACKS)
    args=p.parse_args()
    blocked={c["id"] for c in read(args.withhold)["clips"]}
    index=links(args.names,blocked)
    srcs=inventory()
    sink=Shards(args.out/"windows",TABLE)
    reports={k:table(k,args.work,args.other,srcs,index[k],sink) for k in args.packs}
    if list(args.packs)==list(PACKS) and (any(index.values()) or sum(v["unique"] for v in reports.values())!=3016241):
        raise ValueError("Incomplete candidate survey")
    write(args.out/"manifests/windows.json",dict(**sink.finish(),packs=reports))
    if args.attempts:
        copy_readings(args.work,args.out,args.packs)


if __name__=="__main__":
    main()
