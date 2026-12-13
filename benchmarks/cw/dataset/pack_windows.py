"""Pack every redistributable survey WAV as a lossless indexed FLAC stream.

Each *.bin file concatenates FLAC objects. An object is independently readable
with a single range request. A full round trip and ID check is mandatory.
"""

import argparse
import hashlib
import io
import json
import os
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import soundfile as sf

HERE = Path(__file__).resolve().parent
REVIEW = HERE.parent / "review/dec12"
LOCAL = ("primary","deep","transient","burst","hdsdr-drift")
OTHER = ("public", "public-drift", "noise", "noise-drift","legacy-drift","legacy","wide-drift","wide")
HOSTED=("external","external-drift")
PACKS=LOCAL+OTHER+HOSTED
PER_PART=2048
SCHEMA=pa.schema([("window_id",pa.string()),("offset",pa.int64()),("size",pa.int32()),
                  ("frames",pa.int32()),("sha256",pa.string())])


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def write(path,data):
    path.parent.mkdir(exist_ok=True,parents=True)
    tmp=path.with_suffix(path.suffix+".tmp")
    tmp.write_bytes((json.dumps(data,indent=2,sort_keys=True)+"\n").encode())
    tmp.replace(path)


def folder(pack,work,supplement):
    return work if pack=="primary" else (work if pack in LOCAL else supplement)/pack


def identifiers(directory,pack):
    lock=read(REVIEW/(pack+"-read-lock.json"))
    if lock["survey"]!=pack:
        raise ValueError("Unexpected reader lock")
    uri=(directory/"index.sqlite3").resolve().as_uri()+"?mode=ro"
    with closing(sqlite3.connect(uri,uri=True)) as db:
        ids=[r[0] for r in db.execute("SELECT DISTINCT id FROM channels ORDER BY id")]
    if len(ids)!=lock["channels"]:
        raise ValueError("Incomplete waveform list")
    full=ids
    if lock.get("controls"):
        controls=directory/"controls.jsonl"
        if sha(controls)!=lock["controls_sha256"]:
            raise ValueError("Unexpected embedded controls")
        with controls.open("rb") as f:
            full=sorted(ids+[json.loads(r)["id"] for r in f])
        if len(set(full))!=len(ids)+lock["controls"]:
            raise ValueError("Controls collide with observed data")
    if hashlib.sha256("".join(full).encode()).hexdigest()!=lock["ids_sha256"]:
        raise ValueError("Wrong or missing survey windows")
    return ids


def encoded(job):
    path,ident=job
    data=path.read_bytes()
    if (len(data)<46 or data[:4]!=b"RIFF" or data[36:40]!=b"data"
        or hashlib.sha256(b"8000/2/"+data[44:]).hexdigest()!=ident):
        raise ValueError(f"Changed waveform {ident}")
    pcm=np.frombuffer(data,dtype="<i2",offset=44)
    with io.BytesIO() as tmp:
        sf.write(tmp,pcm,8000,subtype="PCM_16",format="FLAC",compression_level=0.5)
        packed=tmp.getvalue()
    copy,rate=sf.read(io.BytesIO(packed),dtype="int16")
    if rate!=8000 or not np.array_equal(pcm,copy):
        raise ValueError("Lossy FLAC")
    return ident,packed,len(pcm)


def part(pool, directory, pack, number, ids, output, cache):
    stem=f"{pack}/{number:05d}"
    obj=output/"window_audio"/(stem+".bin")
    index=output/"window_index"/(stem+".parquet")
    seal=cache/"encoded"/(stem+".json")
    code=hashlib.sha256("".join(ids).encode()).hexdigest()
    if seal.exists():
        record=read(seal)
        if (record["ids"]!=code or record["entries"]!=len(ids)
           or obj.stat().st_size!=record["bytes"] or index.stat().st_size!=record["index_bytes"]):
            raise ValueError("Inconsistent partial build")
        return record
    obj.parent.mkdir(parents=True,exist_ok=True)
    index.parent.mkdir(parents=True,exist_ok=True)
    temp=obj.with_suffix(".partial")
    jobs=((directory/"blind/audio"/(ident+".wav"),ident) for ident in ids)
    rows=[]
    h=hashlib.sha256()
    with temp.open("wb",buffering=2**22) as f:
        for ident,block,length in pool.map(encoded,jobs):
            rows.append((ident,f.tell(),len(block),length,hashlib.sha256(block).hexdigest()))
            f.write(block)
            h.update(block)
    if len(ids)!=len(rows) or temp.stat().st_size>=2_000_000_000:
        raise ValueError("Unexpected chunk")
    tmp=index.with_suffix(".partial")
    pq.write_table(pa.Table.from_arrays(list(zip(*rows)),schema=SCHEMA),tmp,compression="zstd")
    temp.replace(obj)
    tmp.replace(index)
    if h.hexdigest()!=sha(obj):
        raise ValueError("On-disk checksum error")
    record=dict(pack=pack,entries=len(rows),frames=sum(v[3] for v in rows),ids=code,
                path=obj.relative_to(output).as_posix(),sha256=h.hexdigest(),bytes=obj.stat().st_size,
                index=index.relative_to(output).as_posix(),index_sha256=sha(index),index_bytes=index.stat().st_size)
    write(seal,record)
    return record


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("work",type=Path)
    p.add_argument("other",type=Path)
    p.add_argument("out",type=Path)
    p.add_argument("cache",type=Path)
    p.add_argument("--packs",choices=LOCAL+OTHER,nargs="+",default=OTHER+LOCAL)
    p.add_argument("--threads",type=int,default=2)
    p.add_argument("--start",type=int,default=0)
    p.add_argument("--stride",type=int,default=1)
    args=p.parse_args()
    if not 0<=args.start<args.stride:
        p.error("Require 0 <= start < stride")
    print("started",os.getpid(),sf.__libsndfile_version__,flush=True)
    with ThreadPoolExecutor(args.threads) as pool:
        for pack in args.packs:
            directory=folder(pack,args.work,args.other)
            ids=identifiers(directory,pack)
            for i in range(args.start*PER_PART,len(ids),PER_PART*args.stride):
                n=i//PER_PART
                result=part(pool,directory,pack,n,ids[i:i+PER_PART],args.out,args.cache)
                print(pack,n,min(len(ids),i+PER_PART),len(ids),result["bytes"],flush=True)


if __name__=="__main__":
    main()
