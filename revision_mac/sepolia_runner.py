#!/usr/bin/env python3
"""Optional public testnet chain-stage validation. Only Sepolia chain ID 11155111.
Uses synthetic digest inputs, not an end-to-end remote IPFS benchmark.
No private keys/RPC URLs written to experiment files; never use a mainnet wallet.
"""
import argparse
import csv
from decimal import Decimal
import datetime as dt
import getpass
import json
import os
from pathlib import Path
import random
import sys
import time
from web3 import Web3
from solcx import get_installed_solc_versions
from local_runner import ROOT, SOLC, SPECS, compile_variant, warm_args, args_for, CSVLog, now, write_json
from merkle import build, proof

VARIANTS=("hybrid_basic","hybrid_optimized","optimized_gated","optimized_gated_unique","merkle_batch")
FIELDS=["variant","phase","trial","contract","batch_size","tx_hash","block","status","gas_used",
        "effective_gas_price_wei","actual_fee_wei","actual_fee_test_eth","send_to_receipt_ms","receipt_block_timestamp","digest_or_root_hex"]

class Public:
    def __init__(self,w3,account,cap,limit,log,pending):
        self.w3=w3; self.account=account; self.cap=cap; self.limit=limit
        self.log=log; self.pending=pending; self.spent=0
    def tx(self,fn,v,phase,trial,contract="",batch_size=1,digest=""):
        w3=self.w3; addr=self.account.address
        if w3.eth.chain_id!=11155111:
            raise RuntimeError("Network changed; refusing to send")
        estimated=fn.estimate_gas({"from":addr})
        gas=(int(estimated)*12+9)//10
        base=int(w3.eth.get_block("latest").get("baseFeePerGas",0))
        tip=min(int(w3.to_wei(1,"gwei")),self.cap//4)
        if base+tip>self.cap: raise RuntimeError("Base fee exceeds configured fee cap")
        max_fee=min(self.cap,base*2+tip)
        maximum=gas*max_fee
        if self.spent+maximum>self.limit or w3.eth.get_balance(addr)<maximum:
            raise RuntimeError("Test-ETH spending cap or wallet balance insufficient; stop")
        tx=fn.build_transaction({"from":addr,"chainId":11155111,"nonce":w3.eth.get_transaction_count(addr,"pending"),
                                 "gas":gas,"maxFeePerGas":max_fee,"maxPriorityFeePerGas":tip,"value":0})
        signed=self.account.sign_transaction(tx)
        # Record the signed tx hash before broadcast; even an uncertain send is traceable.
        expected=Web3.to_hex(signed.hash)
        self.pending.write(json.dumps({"phase":phase,"variant":v,"trial":trial,"tx_hash":expected,"utc":now()})+"\n")
        self.pending.flush()
        start=time.perf_counter()
        h=w3.eth.send_raw_transaction(signed.raw_transaction)
        print("Sepolia submitted",v,phase,Web3.to_hex(h),flush=True)
        r=w3.eth.wait_for_transaction_receipt(h,timeout=600,poll_latency=1.0)
        ms=(time.perf_counter()-start)*1000
        price=int(r.effectiveGasPrice); fee=int(r.gasUsed)*price
        self.spent+=fee
        self.log.add(dict(variant=v,phase=phase,trial=trial,contract=contract or (r.contractAddress or ""),
                          batch_size=batch_size,tx_hash=Web3.to_hex(h),block=int(r.blockNumber),status=int(r.status),
                          gas_used=int(r.gasUsed),effective_gas_price_wei=price,actual_fee_wei=fee,
                          actual_fee_test_eth=str(Decimal(fee)/Decimal(10**18)),
                          send_to_receipt_ms=ms,receipt_block_timestamp=int(w3.eth.get_block(r.blockNumber)["timestamp"]),
                          digest_or_root_hex=digest))
        if r.status!=1: raise RuntimeError("Reverted transaction; stop")
        return r

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--trials",type=int,default=10,choices=range(1,31),metavar="1..30")
    p.add_argument("--fee-cap-gwei",default="5")
    p.add_argument("--max-test-eth",default="0.1")
    p.add_argument("--usd-per-eth",default=None,help="Optional hypothetical or documented ETH/USD quote for scenario analysis")
    a=p.parse_args()
    cap=int(Decimal(a.fee_cap_gwei)*10**9); limit=int(Decimal(a.max_test_eth)*10**18)
    if cap<=0 or limit<=0: raise ValueError("positive fee and spending caps required")
    usd=Decimal(a.usd_per_eth) if a.usd_per_eth else None
    if usd is not None and usd<=0: raise ValueError("positive USD price required")
    if SOLC not in {str(v) for v in get_installed_solc_versions()}: raise RuntimeError("install solc 0.8.20 first")
    rpc=getpass.getpass("Sepolia RPC URL (hidden): ").strip()
    w3=Web3(Web3.HTTPProvider(rpc,request_kwargs={"timeout":60}))
    if not w3.is_connected() or w3.eth.chain_id!=11155111: raise RuntimeError("Not Ethereum Sepolia chain 11155111")
    account=w3.eth.account.from_key(getpass.getpass("Dedicated test-only wallet private key (hidden): ").strip())
    print("Sepolia address:",account.address,"test ETH balance:",w3.from_wei(w3.eth.get_balance(account.address),"ether"))
    print(f"Plan: {len(VARIANTS)} deployments, 2 gateway setup, {len(VARIANTS)} warmups, "
          f"{a.trials*len(VARIANTS)} measured writes; no mainnet; fee cap={a.fee_cap_gwei} Gwei, "
          f"total cap={a.max_test_eth} test ETH. A 1-block receipt is not finality.")
    if input("Type SEPOLIA to authorize these testnet transactions: ").strip()!="SEPOLIA":
        print("Cancelled"); return
    out=ROOT/"results"/(dt.datetime.now().strftime("%Y%m%d_%H%M%S")+"_sepolia")
    out.mkdir(parents=True,exist_ok=False)
    meta=dict(status="running",created_utc=now(),network="Ethereum Sepolia",chain_id=11155111,
              address=account.address,optimizer="on",optimizer_runs=200,solc=SOLC,evm_target="shanghai",
              trials=a.trials,planned_measured_writes=a.trials*len(VARIANTS),fee_cap_gwei=a.fee_cap_gwei,
              max_test_eth=a.max_test_eth,starting_block=w3.eth.block_number,
              benchmark="synthetic digest chain-stage only; sequential one-receipt inclusion; not finality",
              batch_size=100,usd_per_eth_scenario=a.usd_per_eth)
    write_json(out/"manifest.json",meta)
    try:
        with CSVLog(out/"sepolia_raw.csv",FIELDS) as log,(out/"broadcast_attempts.jsonl").open("w") as pending:
            pub=Public(w3,account,cap,limit,log,pending)
            C={}
            for v in VARIANTS:
                abi,code=compile_variant(v,True)
                r=pub.tx(w3.eth.contract(abi=abi,bytecode=code).constructor(),v,"deployment",0)
                c=w3.eth.contract(address=r.contractAddress,abi=abi)
                C[v]=c
                if SPECS[v][3]:
                    pub.tx(c.functions.addGateway(account.address),v,"gateway_setup",0,c.address)
                pub.tx(getattr(c.functions,SPECS[v][2])(*warm_args(v)),v,"warmup",0,c.address)
            schedule=random.Random(20261229)
            for trial in range(1,a.trials+1):
                ds=[os.urandom(32) for _ in range(100)]
                d=ds[0]; order=list(VARIANTS); schedule.shuffle(order)
                for v in order:
                    c=C[v]
                    if v=="merkle_batch":
                        levels=build(ds,account.address)
                        root=levels[-1][0]
                        pub.tx(c.functions.registerBatch(root,100),v,"measured",trial,c.address,100,root.hex())
                        bid=c.functions.batchCount().call()
                        if bytes(c.functions.roots(bid).call())!=root: raise RuntimeError("Batch root mismatch")
                        if not c.functions.verifyRecord(bid,0,d,account.address,0,proof(levels,0)).call():
                            raise RuntimeError("Proof verification failure")
                    else:
                        from legacy_v5 import digest_to_cid
                        pub.tx(c.functions.registerData(*args_for(v,b"",d,digest_to_cid(d),d)),
                               v,"measured",trial,c.address,1,d.hex())
                        rid=c.functions.recordCount().call()
                        rec=c.functions.getDataRecord(rid).call({"from":account.address})
                        expected=digest_to_cid(d) if v=="hybrid_basic" else d
                        actual=rec[0] if v=="hybrid_basic" else bytes(rec[0])
                        if actual!=expected: raise RuntimeError("Read-back mismatch")
                print("Sepolia round",trial,"/",a.trials,flush=True)
        rows=[r for r in csv.DictReader((out/"sepolia_raw.csv").open()) if r["phase"]=="measured"]
        import statistics as st
        with CSVLog(out/"sepolia_summary.csv",["variant","batch_size","n","mean_gas","median_inclusion_ms","mean_actual_fee_test_eth"]) as log:
            for v in VARIANTS:
                rs=[r for r in rows if r["variant"]==v]
                log.add(dict(variant=v,batch_size=rs[0]["batch_size"],n=len(rs),
                    mean_gas=st.mean(int(r["gas_used"]) for r in rs),
                    median_inclusion_ms=st.median(float(r["send_to_receipt_ms"]) for r in rs),
                    mean_actual_fee_test_eth=str(st.mean(Decimal(r["actual_fee_test_eth"]) for r in rs))))
        with CSVLog(out/"hypothetical_cost_scenarios.csv",["variant","gas_mean","records_per_tx","gwei","eth_per_tx","eth_per_record","usd_per_eth_assumption","usd_per_tx","usd_per_record"]) as log:
            for v in VARIANTS:
                rs=[r for r in rows if r["variant"]==v]
                gas=st.mean(Decimal(r["gas_used"]) for r in rs); b=int(rs[0]["batch_size"])
                for gwei in (5,20,50):
                    eth=gas*Decimal(gwei)/Decimal(10**9)
                    log.add(dict(variant=v,gas_mean=str(gas),records_per_tx=b,gwei=gwei,eth_per_tx=str(eth),
                        eth_per_record=str(eth/b),usd_per_eth_assumption=str(usd) if usd is not None else "",
                        usd_per_tx=str(eth*usd) if usd is not None else "",usd_per_record=str(eth*usd/b) if usd is not None else ""))
        meta["status"]="complete"
    except BaseException as e:
        # Do not persist provider error text: it can carry a private RPC URL or token.
        meta.update(status="failed",error_type=type(e).__name__)
        print("Stopped:",type(e).__name__,"Inspect broadcast_attempts.jsonl before any retry; don't blindly resend.")
        raise SystemExit(1) from None
    finally:
        meta["finished_utc"]=now()
        write_json(out/"manifest.json",meta)
        print("RESULT DIRECTORY:", out,flush=True)

if __name__=="__main__":
    try:
        main()
    except Exception as e:
        print("Preflight/run stopped:",type(e).__name__,"Check local configuration; do not share the RPC URL or key.")
        sys.exit(1)
