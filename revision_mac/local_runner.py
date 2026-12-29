#!/usr/bin/env python3
"""Revision experiments on a dedicated local Ganache + existing Kubo, not public chain."""
import argparse
import collections
import csv
import datetime as dt
import hashlib
import importlib.metadata as md
import json
import os
from pathlib import Path
import platform
import random
import statistics as st
import subprocess
import sys
import tempfile
import time
from Crypto.Cipher import AES
from Crypto.Random import get_random_bytes
from solcx import compile_source, get_installed_solc_versions
from web3 import Web3
import legacy_v5 as old
from merkle import build, proof, verify

ROOT = Path(__file__).resolve().parent
SOLC = "0.8.20"
SIZES = (1024, 2048, 5120, 10240)
KINDS = ("random", "json")
BATCHES = (1, 10, 25, 50, 100)
SEED = 20261229
MAIN = ("direct_onchain", "hybrid_basic", "hybrid_optimized", "provchain_style",
        "optimized_gated", "optimized_gated_unique")
SPECS = {r[0]: (r[1], r[2], r[3], r[5]) for r in old.REGISTRIES}
SPECS["merkle_batch"] = ("MerkleBatchRegistry.sol", "MerkleBatchRegistry", "registerBatch", False)
HYBRIDS = {"hybrid_basic","hybrid_optimized","optimized_gated","optimized_gated_unique"}

def now():
    return dt.datetime.now(dt.timezone.utc).isoformat()

def write_json(path, obj):
    path.write_text(json.dumps(obj, indent=2, ensure_ascii=False)+"\n", encoding="utf-8")

def elapsed(start):
    return (time.perf_counter()-start)*1000

def shell_version(args):
    try:
        return subprocess.check_output(args, text=True, stderr=subprocess.DEVNULL).strip()
    except (OSError, subprocess.CalledProcessError):
        return None

def digest_of(cid):
    d = old.cid_to_digest(cid)
    if len(d) != 32 or old.digest_to_cid(d) != cid:
        raise ValueError("CID is not losslessly reconstructed CIDv0/sha2-256")
    return d

def compile_variant(variant, optimize=True):
    file, name, _, _ = SPECS[variant]
    compiled = compile_source((ROOT/"contracts"/file).read_text(encoding="utf-8"),
                              output_values=["abi","bin"], solc_version=SOLC,
                              evm_version="shanghai", optimize=optimize, optimize_runs=200)
    matches = [item for qualified, item in compiled.items() if qualified.endswith(":"+name)]
    if len(matches) != 1:
        raise RuntimeError("Unexpected compilation result for "+name)
    return matches[0]["abi"], matches[0]["bin"]

def local_w3(url):
    if url != "http://127.0.0.1:8547":
        raise ValueError("Use dedicated local Ganache at 127.0.0.1:8547")
    w3 = Web3(Web3.HTTPProvider(url, request_kwargs={"timeout": 120}))
    if not w3.is_connected() or w3.eth.chain_id != 1337:
        raise RuntimeError("Start Ganache on port 8547 (chain ID 1337)")
    if "ganache" not in w3.client_version.lower() or "7.9.2" not in w3.client_version:
        raise RuntimeError("Expected Ganache 7.9.2; actual: "+w3.client_version)
    if not w3.eth.accounts:
        raise RuntimeError("No unlocked local accounts")
    if w3.eth.get_block("latest")["gasLimit"] < 8_000_000:
        raise RuntimeError("Local block gas limit too low for 10KB baseline")
    return w3

def metadata(w3):
    deps = {}
    for name in ("web3","py-solc-x","pycryptodome","requests","base58"):
        deps[name] = md.version(name)
    iv = old.ipfs_version()
    if SOLC not in {str(v) for v in get_installed_solc_versions()}:
        raise RuntimeError("solc 0.8.20 not installed; follow setup instructions")
    # Explicit lengths are tested using actual installed crypto implementation.
    default_nonce_len = len(AES.new(get_random_bytes(32), AES.MODE_GCM).nonce)
    if default_nonce_len != 16:
        raise RuntimeError("Legacy nonce length differs from handoff's 16-byte decode")
    return dict(created_utc=now(), os=platform.platform(), machine=platform.machine(),
                cpu=shell_version(["sysctl","-n","machdep.cpu.brand_string"]) or platform.processor(),
                python=platform.python_version(), deps=deps,
                node=shell_version(["node","--version"]), ganache=w3.client_version,
                chain_id=w3.eth.chain_id, block_gas_limit=w3.eth.get_block("latest")["gasLimit"],
                ipfs=iv, solc=SOLC, evm_target="shanghai", optimizer_runs=200,
                legacy_default_nonce_bytes=default_nonce_len, revision_nonce_bytes=16,
                nonce_policy="explicit CSPRNG 16-byte random nonce; check no repeats in process; new random 256-bit key per run",
                seed=SEED, sources={str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest()
                                  for p in sorted(list((ROOT/"contracts").glob("*.sol"))+list(ROOT.glob("*.py")))})

class CSVLog:
    def __init__(self, path, fields):
        self.f = path.open("w", encoding="utf-8", newline="")
        self.w = csv.DictWriter(self.f, fieldnames=fields)
        self.w.writeheader()
    def add(self, row):
        self.w.writerow(row)
        self.f.flush()
    def __enter__(self):
        return self
    def __exit__(self,*args):
        self.f.close()

class Local:
    def __init__(self, w3):
        self.w3=w3
        self.sender=w3.eth.accounts[0]
    def tx(self, fn):
        start=time.perf_counter()
        h=fn.transact({"from":self.sender})
        receipt=self.w3.eth.wait_for_transaction_receipt(h, timeout=180)
        ms=elapsed(start)
        if receipt.status != 1:
            raise RuntimeError("Transaction reverted: "+Web3.to_hex(h))
        # Calldata collected after timed part; can explain digest-zero-byte variation.
        data=self.w3.eth.get_transaction(h)["input"]
        data=Web3.to_bytes(hexstr=data) if isinstance(data,str) else bytes(data)
        return dict(tx_hash=Web3.to_hex(h), gas_used=int(receipt.gasUsed),
                    chain_ms=round(ms,6), block=int(receipt.blockNumber), calldata_zero_bytes=data.count(0)), receipt
    def deploy(self, variant, optimize, warm_args):
        abi, code=compile_variant(variant,optimize)
        _, r=self.tx(self.w3.eth.contract(abi=abi,bytecode=code).constructor())
        c=self.w3.eth.contract(address=r.contractAddress,abi=abi)
        gate=None
        if SPECS[variant][3]:
            gate,_=self.tx(c.functions.addGateway(self.sender))
        warm,_=self.tx(getattr(c.functions,SPECS[variant][2])(*warm_args))
        return c, dict(variant=variant,optimizer="on" if optimize else "off",address=c.address,
                       deployment_tx=Web3.to_hex(r.transactionHash), deployment_gas=int(r.gasUsed),
                       gateway_setup=gate,warmup=warm)

def args_for(v, payload, digest, cid, file_hash):
    if v=="direct_onchain": return payload,"SensorNode"
    if v=="provchain_style": return file_hash,"UPLOAD"
    if v=="provchain_packed": return file_hash,0
    if v=="hybrid_basic": return cid,"SensorNode"
    if v=="bytes32_unpacked": return digest,"SensorNode"
    if v=="string_packed": return cid,0
    return digest,0

def warm_args(v):
    d=hashlib.sha256(("warmup-"+v).encode()).digest()
    # Preserve original main warmup convention for direct; nonzero counter for all.
    if v=="merkle_batch": return d,1
    return args_for(v,b"warmup",d,old.digest_to_cid(d),d)

def deploy_set(local, variants, opt, out):
    contracts, meta={},[]
    for v in variants:
        contracts[v], m=local.deploy(v,opt,warm_args(v))
        meta.append(m)
        print("Deployed",v,"optimizer",m["optimizer"],flush=True)
        write_json(out,meta)
    return contracts

TX_FIELDS=["tx_hash","gas_used","chain_ms","block","calldata_zero_bytes"]
MAIN_FIELDS=["optimizer","variant","payload_type","payload_size","trial","seq","write_order","read_order",
             "contract","cid_digest_hex","nonce_hex","enc_ms","offchain_ms","total_ms",
             "read_chain_ms","read_offchain_ms","read_dec_ms","read_total_ms","read_ok","cid_roundtrip_ok"]+TX_FIELDS

def main_suite(local, out, n):
    C=deploy_set(local,MAIN,True,out/"main_deployments.json")
    rng=random.Random(SEED)
    payload_rng=random.Random(SEED+1)
    key=get_random_bytes(32)
    seen=set()
    seq=0
    with CSVLog(out/"main_raw.csv",MAIN_FIELDS) as log, tempfile.TemporaryDirectory(prefix="iot_prov_") as temp:
        path=Path(temp)/"blob.bin"
        for trial in range(1,n+1):
            conds=[(k,s) for k in KINDS for s in SIZES]
            rng.shuffle(conds)
            for kind,size in conds:
                seq+=1
                payload=old.make_payload(kind,size,payload_rng)
                start=time.perf_counter()
                nonce=get_random_bytes(16)
                if nonce in seen: raise RuntimeError("Nonce repeated; stop experiment")
                seen.add(nonce)
                cipher=AES.new(key,AES.MODE_GCM,nonce=nonce)
                ct,tag=cipher.encrypt_and_digest(payload)
                blob=nonce+tag+ct
                enc_ms=elapsed(start)
                start=time.perf_counter()
                cid=old.ipfs_add(blob)
                ipfs_ms=elapsed(start)
                digest=digest_of(cid)
                start=time.perf_counter()
                path.write_bytes(blob)
                file_hash=hashlib.sha256(blob).digest()
                disk_ms=elapsed(start)
                order=list(MAIN)
                rng.shuffle(order)
                rows={}
                for i,v in enumerate(order,1):
                    c=C[v]
                    fn=getattr(c.functions,SPECS[v][2])(*args_for(v,payload,digest,cid,file_hash))
                    tx,_=local.tx(fn)
                    e=0.0 if v=="direct_onchain" else enc_ms
                    o=0.0 if v=="direct_onchain" else disk_ms if v=="provchain_style" else ipfs_ms
                    rows[v]=dict(optimizer="on",variant=v,payload_type=kind,payload_size=size,
                                 trial=trial,seq=seq,write_order=i,contract=c.address,
                                 cid_digest_hex=digest.hex(),nonce_hex=nonce.hex(),enc_ms=e,
                                 offchain_ms=o,total_ms=e+o+tx["chain_ms"],cid_roundtrip_ok=1,**tx)
                order=list(MAIN)
                rng.shuffle(order)
                for i,v in enumerate(order,1):
                    c=C[v]
                    rid=c.functions.recordCount().call()
                    t=time.perf_counter()
                    if v=="direct_onchain":
                        rec=c.functions.getRawRecord(rid).call({"from":local.sender})
                        rchain=elapsed(t)
                        roff=rdec=0.0
                        ok=bytes(rec[0])==payload
                    elif v=="provchain_style":
                        rec=c.functions.getRecord(rid).call({"from":local.sender})
                        rchain=elapsed(t)
                        t=time.perf_counter(); got=path.read_bytes(); roff=elapsed(t)
                        t=time.perf_counter(); plain=old.aes_gcm_decrypt(got,key); rdec=elapsed(t)
                        ok=plain==payload and hashlib.sha256(got).digest()==bytes(rec[0])
                    else:
                        rec=c.functions.getDataRecord(rid).call({"from":local.sender})
                        rchain=elapsed(t)
                        read_cid=rec[0] if v=="hybrid_basic" else old.digest_to_cid(rec[0])
                        t=time.perf_counter(); got=old.ipfs_cat(read_cid); roff=elapsed(t)
                        t=time.perf_counter(); plain=old.aes_gcm_decrypt(got,key); rdec=elapsed(t)
                        ok=plain==payload and read_cid==cid
                    row=rows[v]
                    row.update(read_order=i,read_chain_ms=rchain,read_offchain_ms=roff,
                               read_dec_ms=rdec,read_total_ms=rchain+roff+rdec,read_ok=int(ok))
                    log.add(row)
                    if not ok: raise RuntimeError("Read-back mismatch: "+v)
            print("Main round",trial,"/",n,flush=True)

def ablation_suite(local,out,n_off,n_on):
    rng=random.Random(SEED+2)
    fields=["optimizer","variant","trial","order","contract","input_digest_hex"]+TX_FIELDS
    with CSVLog(out/"ablation_raw.csv",fields) as log:
        for opt,n in [(False,n_off),(True,n_on)]:
            vs=list(oldkey for oldkey in SPECS if oldkey!="merkle_batch")
            label="on" if opt else "off"
            C=deploy_set(local,vs,opt,out/f"ablation_{label}_deployments.json")
            for trial in range(1,n+1):
                d=os.urandom(32); payload=os.urandom(1024)
                order=vs[:]; rng.shuffle(order)
                for i,v in enumerate(order,1):
                    tx,_=local.tx(getattr(C[v].functions,SPECS[v][2])(*args_for(v,payload,d,old.digest_to_cid(d),d)))
                    log.add(dict(optimizer=label,variant=v,trial=trial,order=i,contract=C[v].address,
                                 input_digest_hex=d.hex(),**tx))
                if trial%5==0 or trial==n: print("Ablation",label,trial,"/",n,flush=True)

MERKLE_FIELDS=["optimizer","variant","batch_size","trial","order","contract","digest_or_root_hex",
               "tree_build_ms","register_ms","gas_per_record","proof_index","proof_depth","proof_bytes",
               "proof_build_ms","proof_verify_call_ms","proof_verify_tx_hash","proof_verify_tx_gas",
               "valid_proof_ok","tampered_proof_rejected"]+TX_FIELDS

def merkle_suite(local,out,n):
    C=deploy_set(local,("hybrid_optimized","merkle_batch"),True,out/"merkle_deployments.json")
    ref,batch=C["hybrid_optimized"],C["merkle_batch"]
    rng=random.Random(SEED+3)
    with CSVLog(out/"merkle_raw.csv",MERKLE_FIELDS) as log, (out/"merkle_proofs.jsonl").open("w",encoding="utf-8") as proofs:
        for trial in range(1,n+1):
            # Synthetic 32-byte CIDv0-compatible digests (not actual IPFS objects).
            # Same first digest used for reference registration and all batch sizes in a round.
            ds=[os.urandom(32) for _ in range(max(BATCHES))]
            order=[0,*BATCHES]; rng.shuffle(order)
            for pos,b in enumerate(order,1):
                if b==0:
                    tx,_=local.tx(ref.functions.registerData(ds[0],0))
                    log.add(dict(optimizer="on",variant="per_record",batch_size=1,trial=trial,order=pos,
                                 contract=ref.address,digest_or_root_hex=ds[0].hex(),tree_build_ms=0,
                                 register_ms=tx["chain_ms"],gas_per_record=tx["gas_used"],**tx))
                    continue
                start=time.perf_counter()
                levels=build(ds[:b],local.sender)
                root=levels[-1][0]
                build_ms=elapsed(start)
                tx,_=local.tx(batch.functions.registerBatch(root,b))
                bid=batch.functions.batchCount().call()
                if bytes(batch.functions.roots(bid).call())!=root: raise RuntimeError("Root mismatch")
                idx=rng.randrange(b)
                start=time.perf_counter(); siblings=proof(levels,idx); proof_ms=elapsed(start)
                if not verify(root,idx,ds[idx],local.sender,0,siblings): raise RuntimeError("Offchain proof mismatch")
                fn=batch.functions.verifyRecord(bid,idx,ds[idx],local.sender,0,siblings)
                start=time.perf_counter(); good=fn.call({"from":local.sender}); verify_ms=elapsed(start)
                bad=bytes([ds[idx][0]^1])+ds[idx][1:]
                accepted_bad=batch.functions.verifyRecord(bid,idx,bad,local.sender,0,siblings).call({"from":local.sender})
                if not good or accepted_bad: raise RuntimeError("Onchain proof test failed")
                vtx,_=local.tx(fn)  # Actual transaction to view method; cost includes intrinsic tx gas.
                log.add(dict(optimizer="on",variant="merkle_batch",batch_size=b,trial=trial,order=pos,
                             contract=batch.address,digest_or_root_hex=root.hex(),tree_build_ms=build_ms,
                             register_ms=build_ms+tx["chain_ms"],gas_per_record=tx["gas_used"]/b,
                             proof_index=idx,proof_depth=len(siblings),proof_bytes=32*len(siblings),
                             proof_build_ms=proof_ms,proof_verify_call_ms=verify_ms,
                             proof_verify_tx_hash=vtx["tx_hash"],proof_verify_tx_gas=vtx["gas_used"],
                             valid_proof_ok=int(good),tampered_proof_rejected=int(not accepted_bad),**tx))
                proofs.write(json.dumps(dict(trial=trial,batch_size=b,batch_id=bid,root=root.hex(),
                    owner=local.sender,device_type=0,digests=[d.hex() for d in ds[:b]],proof_index=idx,
                    siblings=[s.hex() for s in siblings],register_tx_hash=tx["tx_hash"]))+"\n")
                proofs.flush()
            print("Merkle round",trial,"/",n,flush=True)

def summarize_file(path, groups, metrics):
    rows=list(csv.DictReader(path.open(encoding="utf-8")))
    by=collections.defaultdict(list)
    for r in rows: by[tuple(r[g] for g in groups)].append(r)
    fields=groups+["metric","n","mean","sd","median","p95","min","max"]
    with CSVLog(path.with_name(path.stem.replace("_raw","")+"_summary.csv"),fields) as log:
        for key, records in sorted(by.items()):
            for m in metrics:
                vals=sorted(float(r[m]) for r in records if r.get(m,"")!="")
                if not vals: continue
                log.add(dict(zip(groups,key),metric=m,n=len(vals),mean=st.mean(vals),
                             sd=st.stdev(vals) if len(vals)>1 else "",median=st.median(vals),
                             p95=vals[round(.95*(len(vals)-1))],min=vals[0],max=vals[-1]))

def run():
    p=argparse.ArgumentParser()
    p.add_argument("--mode",choices=["check","smoke","full"],default="check")
    p.add_argument("--part",choices=["all","main","ablation","merkle"],default="all")
    a=p.parse_args()
    w3=local_w3("http://127.0.0.1:8547")
    meta=metadata(w3)
    print(json.dumps(meta,indent=2),flush=True)
    if a.mode=="check":
        for v in SPECS: compile_variant(v,True)
        print("Preflight OK: contracts compile; Ganache and Kubo reachable.")
        return
    # Full protocol checks before spending time.
    if not meta["ipfs"].startswith("0.43.0"):
        print("WARNING: Kubo version differs; retain actual value and report environment difference.",flush=True)
    n=1 if a.mode=="smoke" else 30
    off=1 if a.mode=="smoke" else 60
    out=ROOT/"results"/(dt.datetime.now().strftime("%Y%m%d_%H%M%S")+"_"+a.mode+"_"+a.part)
    out.mkdir(parents=True,exist_ok=False)
    meta.update(mode=a.mode,part=a.part,config=dict(main_rounds=n,ablation_off=off,ablation_on=n,merkle_rounds=n),
                starting_block=w3.eth.block_number,status="running",smoke_not_for_publication=a.mode=="smoke")
    write_json(out/"manifest.json",meta)
    local=Local(w3)
    try:
        if a.part in ("all","main"):
            main_suite(local,out,n)
            summarize_file(out/"main_raw.csv",["variant","payload_type","payload_size"],["gas_used","total_ms","chain_ms","read_total_ms","read_ok"])
        if a.part in ("all","ablation"):
            ablation_suite(local,out,off,n)
            summarize_file(out/"ablation_raw.csv",["optimizer","variant"],["gas_used"])
        if a.part in ("all","merkle"):
            merkle_suite(local,out,n)
            summarize_file(out/"merkle_raw.csv",["variant","batch_size"],["gas_used","gas_per_record","register_ms","chain_ms","tree_build_ms","proof_bytes","proof_verify_tx_gas","proof_verify_call_ms"])
        meta["status"]="complete"
    except BaseException as e:
        meta["status"]="failed"; meta["error"]=f"{type(e).__name__}: {e}"
        raise
    finally:
        meta.update(finished_utc=now(),ending_block=w3.eth.block_number)
        write_json(out/"manifest.json",meta)
        print("RESULT DIRECTORY:",out,flush=True)

if __name__=="__main__":
    run()
