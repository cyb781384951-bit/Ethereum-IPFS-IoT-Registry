"""Independent structural checks of completed result folders (stdlib only).
Does not authenticate the blockchain or independently recreate the measurements.
"""
import argparse
import collections
import csv
import json
from pathlib import Path

def must(condition,message):
    if not condition: raise ValueError(message)

def read(p):
    with p.open(encoding="utf-8",newline="") as f: return list(csv.DictReader(f))

def check_groups(rows, keys, expected, n, trials=True):
    groups=collections.defaultdict(list)
    for r in rows: groups[tuple(r[k] for k in keys)].append(r)
    must(set(groups)==set(expected),f"Group mismatch for {keys}")
    for key, group in groups.items():
        size=n(key) if callable(n) else n
        must(len(group)==size,f"{key}: expected {size}, found {len(group)}")
        if trials: must(sorted(int(r["trial"]) for r in group)==list(range(1,size+1)),f"{key}: trial mismatch")
    return groups

def txs(rows,key="tx_hash"):
    vals=[r[key] for r in rows]
    must(all(x.startswith("0x") and len(x)==66 for x in vals),f"Invalid {key}")
    must(len(set(vals))==len(vals),f"Duplicate {key}")
    return set(vals)

def validate(path):
    m=json.loads((path/"manifest.json").read_text())
    must(m["status"]=="complete","Manifest not complete")
    if m.get("network")=="Ethereum Sepolia":
        r=read(path/"sepolia_raw.csv")
        txs(r)
        must(all(x["status"]=="1" and int(x["gas_used"])>0 and int(x["actual_fee_wei"])==int(x["gas_used"])*int(x["effective_gas_price_wei"]) for x in r),"Bad receipt/cost fields")
        measured=[x for x in r if x["phase"]=="measured"]
        expected=[(v,) for v in ("hybrid_basic","hybrid_optimized","optimized_gated","optimized_gated_unique","merkle_batch")]
        check_groups(measured,["variant"],expected,m["trials"])
        print("Sepolia complete:",len(measured),"measured writes; inspect receipts independently.")
        return
    cfg=m["config"]; part=m["part"]; alltx=set()
    if part in ("all","main"):
        r=read(path/"main_raw.csv")
        variants=("direct_onchain","hybrid_basic","hybrid_optimized","provchain_style","optimized_gated","optimized_gated_unique")
        expected=[(v,k,str(s)) for v in variants for k in ("random","json") for s in (1024,2048,5120,10240)]
        check_groups(r,["variant","payload_type","payload_size"],expected,cfg["main_rounds"])
        must(all(x["optimizer"]=="on" and x["read_ok"]=="1" and x["cid_roundtrip_ok"]=="1" for x in r),"Main verification failed")
        byseq=collections.defaultdict(list)
        for x in r: byseq[int(x["seq"])].append(x)
        nonce=[]
        for seq,g in byseq.items():
            must(len(g)==6 and len({x["nonce_hex"] for x in g})==1 and len({x["cid_digest_hex"] for x in g})==1,f"Main trial mismatch {seq}")
            must(sorted(int(x["write_order"]) for x in g)==list(range(1,7)) and sorted(int(x["read_order"]) for x in g)==list(range(1,7)),"Order mismatch")
            nonce.append(g[0]["nonce_hex"])
        must(len(nonce)==cfg["main_rounds"]*8 and len(set(nonce))==len(nonce),"Nonce count mismatch")
        alltx|=txs(r)
        print("Main:",len(r),"read-backs,",len(nonce),"unique nonce trials")
    if part in ("all","ablation"):
        r=read(path/"ablation_raw.csv")
        vs=("direct_onchain","provchain_style","provchain_packed","hybrid_basic","bytes32_unpacked","string_packed","hybrid_optimized","optimized_gated","optimized_gated_unique")
        check_groups(r,["optimizer","variant"],[(o,v) for o in ("off","on") for v in vs],lambda key:cfg["ablation_"+key[0]])
        t=txs(r); must(not alltx&t,"Duplicate hash between sections"); alltx|=t
        print("Ablation:",len(r),"writes")
    if part in ("all","merkle"):
        r=read(path/"merkle_raw.csv")
        check_groups(r,["variant","batch_size"],[("per_record","1")]+[("merkle_batch",str(b)) for b in (1,10,25,50,100)],cfg["merkle_rounds"])
        batch=[x for x in r if x["variant"]=="merkle_batch"]
        must(all(x["valid_proof_ok"]=="1" and x["tampered_proof_rejected"]=="1" and
                 int(x["proof_bytes"])==int(x["proof_depth"])*32 for x in batch),"Proof verification failure")
        evidence=[json.loads(line) for line in (path/"merkle_proofs.jsonl").read_text().splitlines()]
        must(len(evidence)==len(batch),"Missing proof log")
        from merkle import build,proof,verify
        by_hash={x["tx_hash"]:x for x in batch}
        must(len({x["register_tx_hash"] for x in evidence})==len(batch),"Duplicate proof evidence")
        for e in evidence:
            row=by_hash[e["register_tx_hash"]]
            ds=[bytes.fromhex(d) for d in e["digests"]]
            levels=build(ds,e["owner"],e["device_type"])
            root=bytes.fromhex(e["root"])
            idx=e["proof_index"]; siblings=[bytes.fromhex(s) for s in e["siblings"]]
            must(len(ds)==int(row["batch_size"]) and root.hex()==row["digest_or_root_hex"] and
                 root==levels[-1][0] and siblings==proof(levels,idx) and
                 verify(root,idx,ds[idx],e["owner"],e["device_type"],siblings),"Proof evidence mismatch")
        t=txs(r)|txs(batch,"proof_verify_tx_hash")
        must(len(t)==len(r)+len(batch) and not alltx&t,"Duplicate Merkle tx hash")
        alltx|=t
        print("Merkle:",len(r),"registration writes,",len(batch),"positive proof txs; offline proof recomputation OK")
    print("Structural validation OK:",len(alltx),"unique measured tx hashes")
    if m["mode"]=="smoke": print("SMOKE ONLY — not publication results.")

if __name__=="__main__":
    p=argparse.ArgumentParser(); p.add_argument("results_folder",type=Path)
    validate(p.parse_args().results_folder)
