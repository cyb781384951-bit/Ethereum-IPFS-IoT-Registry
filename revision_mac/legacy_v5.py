"""
run_experiments_v5.py
------------------------------------------------------------------------------
Three experiment parts, run back to back on the same Ganache + Kubo instance.

PART 1  Main comparison (real IPFS), n = 30 trials x 2 payload types x 4 sizes
        Variants: direct_onchain, provchain_style, hybrid_basic, hybrid_optimized
        Measures the WRITE path (Gas, latency) AND the READ path
        (contract read, IPFS download / local file read, decryption) and checks
        that the decrypted payload equals the original (end-to-end integrity).

PART 2  Gas ablation (no IPFS needed; Gas does not depend on payload for these)
        9 registries, n = 60 each, compiler optimizer OFF:
          direct_onchain, provchain_style, provchain_packed,
          hybrid_basic (string CID, unpacked), bytes32_unpacked, string_packed,
          hybrid_optimized (bytes32 + packed),
          optimized_gated (+ write role), optimized_gated_unique (+ duplicate check)

PART 3  Optimizer sensitivity: the same 9 registries compiled with the Solidity
        optimizer ON (200 runs), n = 30 each.

BEFORE RUNNING (same as before):
  1. Ganache running on http://127.0.0.1:8545
  2. `ipfs daemon` running (API on http://127.0.0.1:5001)
  3. All .sol files and this script in the same folder
  4. Dependencies already installed (web3, py-solc-x, pycryptodome, requests, base58)

RUN:   python3 run_experiments_v5.py        (Part 1 only, randomized round order)
       python3 run_experiments_v5.py all    (Parts 1-3)

OUTPUT (next to this script):
  results_raw.csv            Part 1, one row per variant per trial (write + read path)
  results_summary.csv        Part 1, summary per condition
  ablation_raw.csv           Parts 2 and 3, one row per transaction
  ablation_summary.csv       Parts 2 and 3, summary per registry
Send me the console output and all four CSV files.
------------------------------------------------------------------------------
"""

import csv
import hashlib
import json
import os
import random
import statistics
import sys
import time

import base58
import requests
from Crypto.Cipher import AES
from Crypto.Random import get_random_bytes
from solcx import compile_source, install_solc, set_solc_version
from web3 import Web3

GANACHE_URL = "http://127.0.0.1:8545"
IPFS_API = "http://127.0.0.1:5001/api/v0"
SOLC_VERSION = "0.8.20"

N_TRIALS = 30          # Part 1, per (variant, payload type, size)
N_ABLATION = 60        # Part 2, per registry
N_OPT_SENS = 30        # Part 3, per registry
PAYLOAD_SIZES = [1024, 2048, 5120, 10240]
PAYLOAD_TYPES = ["random", "json"]
CIDV0_PREFIX = bytes([0x12, 0x20])

HERE = os.path.dirname(os.path.abspath(__file__))
CLOUD_DIR = os.path.join(HERE, "cloud_sim")

T_CRIT_95 = {
    1: 12.706, 2: 4.303, 3: 3.182, 4: 2.776, 5: 2.571, 6: 2.447, 7: 2.365, 8: 2.306, 9: 2.262,
    10: 2.228, 11: 2.201, 12: 2.179, 13: 2.160, 14: 2.145, 15: 2.131, 16: 2.120, 17: 2.110,
    18: 2.101, 19: 2.093, 20: 2.086, 21: 2.080, 22: 2.074, 23: 2.069, 24: 2.064, 25: 2.060,
    26: 2.056, 27: 2.052, 28: 2.048, 29: 2.045, 30: 2.042,
}


# ----------------------------------------------------------------------------
# helpers
# ----------------------------------------------------------------------------
def compile_contract(filename, contract_name, optimize=False):
    install_solc(SOLC_VERSION)
    set_solc_version(SOLC_VERSION)
    with open(os.path.join(HERE, filename), "r") as f:
        source = f.read()
    kwargs = {"output_values": ["abi", "bin"]}
    if optimize:
        kwargs.update({"optimize": True, "optimize_runs": 200})
    compiled = compile_source(source, **kwargs)
    for key, iface in compiled.items():
        if key.endswith(":" + contract_name):
            return iface["abi"], iface["bin"]
    raise RuntimeError("Contract %s not found in %s" % (contract_name, filename))


def connect():
    w3 = Web3(Web3.HTTPProvider(GANACHE_URL))
    if not w3.is_connected():
        raise SystemExit("Could not connect to Ganache at %s" % GANACHE_URL)
    return w3


def ipfs_version():
    r = requests.post(IPFS_API + "/version", timeout=10)
    r.raise_for_status()
    return r.json().get("Version", "unknown")


def ipfs_add(data):
    r = requests.post(IPFS_API + "/add", params={"cid-version": 0, "pin": "true"},
                      files={"file": ("payload.bin", data)}, timeout=60)
    r.raise_for_status()
    return r.json()["Hash"]


def ipfs_cat(cid):
    r = requests.post(IPFS_API + "/cat", params={"arg": cid}, timeout=60)
    r.raise_for_status()
    return r.content


def deploy(w3, abi, bytecode, deployer):
    contract = w3.eth.contract(abi=abi, bytecode=bytecode)
    tx_hash = contract.constructor().transact({"from": deployer})
    receipt = w3.eth.wait_for_transaction_receipt(tx_hash)
    return w3.eth.contract(address=receipt.contractAddress, abi=abi)


def digest_to_cid(digest):
    return base58.b58encode(CIDV0_PREFIX + bytes(digest)).decode()


def cid_to_digest(cid):
    multihash = base58.b58decode(cid)
    assert multihash[:2] == CIDV0_PREFIX, "not a CIDv0 sha2-256 multihash"
    return multihash[2:]


def random_cid():
    return digest_to_cid(os.urandom(32))


def make_payload(kind, size, rng):
    if kind == "random":
        return os.urandom(size)
    readings, i = [], 0
    while True:
        item = {"device_id": "sensor-%03d" % rng.randint(1, 50), "ts": 1760000000 + i * 10,
                "temp_c": round(rng.uniform(18, 32), 2), "humidity_pct": round(rng.uniform(30, 80), 1),
                "pressure_hpa": round(rng.uniform(990, 1030), 1)}
        cand = readings + [item]
        if len(json.dumps({"readings": cand}, separators=(",", ":")).encode()) > size:
            break
        readings, i = cand, i + 1
    body = json.dumps({"readings": readings}, separators=(",", ":")).encode()
    return body + b" " * (size - len(body))


def aes_gcm_encrypt(payload, key):
    cipher = AES.new(key, AES.MODE_GCM)
    ciphertext, tag = cipher.encrypt_and_digest(payload)
    return cipher.nonce + tag + ciphertext


def aes_gcm_decrypt(blob, key):
    nonce, tag, ct = blob[:16], blob[16:32], blob[32:]
    return AES.new(key, AES.MODE_GCM, nonce=nonce).decrypt_and_verify(ct, tag)


def send_tx(w3, fn, deployer):
    t0 = time.perf_counter()
    tx_hash = fn.transact({"from": deployer})
    receipt = w3.eth.wait_for_transaction_receipt(tx_hash)
    return receipt.gasUsed, (time.perf_counter() - t0) * 1000


def summarize(values):
    n = len(values)
    mean = statistics.mean(values)
    sd = statistics.stdev(values) if n > 1 else 0.0
    t = T_CRIT_95.get(n - 1, 1.96)
    margin = t * sd / (n ** 0.5) if n > 1 else 0.0
    return {"n": n, "mean": mean, "sd": sd, "min": min(values), "max": max(values),
            "median": statistics.median(values),
            "p95": sorted(values)[min(n - 1, int(round(0.95 * (n - 1))))],
            "ci_lo": mean - margin, "ci_hi": mean + margin}


# ----------------------------------------------------------------------------
# registry table for Parts 2 and 3: key, file, contract, function, args builder, needs write role
# ----------------------------------------------------------------------------
REGISTRIES = [
    ("direct_onchain", "DirectOnChainStorage.sol", "DirectOnChainStorage", "registerRawData",
     lambda: (os.urandom(1024), "SensorNode"), False),
    ("provchain_style", "ProvChainStyleRegistry.sol", "ProvChainStyleRegistry", "recordProvenance",
     lambda: (os.urandom(32), "UPLOAD"), False),
    ("provchain_packed", "ProvChainPackedRegistry.sol", "ProvChainPackedRegistry", "recordProvenance",
     lambda: (os.urandom(32), 0), False),
    ("hybrid_basic", "IoTDataRegistry.sol", "IoTDataRegistry", "registerData",
     lambda: (random_cid(), "SensorNode"), False),
    ("bytes32_unpacked", "Bytes32UnpackedRegistry.sol", "Bytes32UnpackedRegistry", "registerData",
     lambda: (os.urandom(32), "SensorNode"), False),
    ("string_packed", "StringPackedRegistry.sol", "StringPackedRegistry", "registerData",
     lambda: (random_cid(), 0), False),
    ("hybrid_optimized", "OptimizedIoTDataRegistry.sol", "OptimizedIoTDataRegistry", "registerData",
     lambda: (os.urandom(32), 0), False),
    ("optimized_gated", "OptimizedGatedRegistry.sol", "OptimizedGatedRegistry", "registerData",
     lambda: (os.urandom(32), 0), True),
    ("optimized_gated_unique", "OptimizedGatedUniqueRegistry.sol", "OptimizedGatedUniqueRegistry", "registerData",
     lambda: (os.urandom(32), 0), True),
]


def gas_suite(w3, deployer, optimize, n, rows, label):
    print("\n" + "=" * 100)
    print("%s  (optimizer %s, n=%d per registry)" % (label, "ON" if optimize else "OFF", n))
    print("=" * 100)
    out = []
    for key, fname, cname, fn, mk, gated in REGISTRIES:
        abi, binary = compile_contract(fname, cname, optimize)
        c = deploy(w3, abi, binary, deployer)
        if gated:
            send_tx(w3, c.functions.addGateway(deployer), deployer)
        cold, _ = send_tx(w3, getattr(c.functions, fn)(*mk()), deployer)   # warm-up (cold first call)
        gas = []
        for t in range(1, n + 1):
            g, _ = send_tx(w3, getattr(c.functions, fn)(*mk()), deployer)
            gas.append(g)
            rows.append({"optimizer": "on" if optimize else "off", "variant": key, "trial": t, "gas_used": g})
        s = summarize(gas)
        out.append({"optimizer": "on" if optimize else "off", "variant": key, "n": s["n"],
                    "gas_mean": round(s["mean"], 2), "gas_sd": round(s["sd"], 2),
                    "gas_min": s["min"], "gas_max": s["max"], "cold_first_call": cold})
        print("  %-24s mean %10.1f  sd %6.1f  min %8d  max %8d  cold-first %8d"
              % (key, s["mean"], s["sd"], s["min"], s["max"], cold))
    return out


# ----------------------------------------------------------------------------
# PART 1
# ----------------------------------------------------------------------------
def part1(w3, deployer):
    print("\n" + "=" * 100)
    print("PART 1  main comparison with real IPFS  (n=%d per condition)" % N_TRIALS)
    print("=" * 100)
    specs = [
        ("direct_onchain", "DirectOnChainStorage.sol", "DirectOnChainStorage"),
        ("hybrid_basic", "IoTDataRegistry.sol", "IoTDataRegistry"),
        ("hybrid_optimized", "OptimizedIoTDataRegistry.sol", "OptimizedIoTDataRegistry"),
        ("provchain_style", "ProvChainStyleRegistry.sol", "ProvChainStyleRegistry"),
    ]
    C = {}
    for variant, fname, cname in specs:
        abi, binary = compile_contract(fname, cname)
        C[variant] = deploy(w3, abi, binary, deployer)
        print("  %-17s -> %s" % (variant, C[variant].address))

    wd = hashlib.sha256(b"warmup").digest()
    cold = {}
    cold["direct_onchain"], _ = send_tx(w3, C["direct_onchain"].functions.registerRawData(b"warmup", "SensorNode"), deployer)
    cold["hybrid_basic"], _ = send_tx(w3, C["hybrid_basic"].functions.registerData(digest_to_cid(wd), "SensorNode"), deployer)
    cold["hybrid_optimized"], _ = send_tx(w3, C["hybrid_optimized"].functions.registerData(wd, 0), deployer)
    cold["provchain_style"], _ = send_tx(w3, C["provchain_style"].functions.recordProvenance(wd, "UPLOAD"), deployer)
    print("  cold first-call Gas (warm-up, not measured):", cold)

    os.makedirs(CLOUD_DIR, exist_ok=True)
    obj_path = os.path.join(CLOUD_DIR, "obj.bin")
    rng = random.Random(2026)
    key = get_random_bytes(32)
    rows, rt_fail, read_fail = [], 0, 0

    conds = [(k, sz) for k in PAYLOAD_TYPES for sz in PAYLOAD_SIZES]
    schedule = []
    for rnd in range(1, N_TRIALS + 1):          # one round = one trial of EVERY condition, in random order
        order = conds[:]
        random.shuffle(order)
        schedule += [(k, sz, rnd) for k, sz in order]
    seq = 0
    print("  schedule: %d rounds x %d conditions, random order inside each round" % (N_TRIALS, len(conds)))
    for kind, size, trial in schedule:
        seq += 1
        payload = make_payload(kind, size, rng)
        t0 = time.perf_counter()
        blob = aes_gcm_encrypt(payload, key)
        enc_ms = (time.perf_counter() - t0) * 1000

        t0 = time.perf_counter()
        cid = ipfs_add(blob)
        ipfs_ms = (time.perf_counter() - t0) * 1000
        digest = cid_to_digest(cid)
        if digest_to_cid(digest) != cid:
            rt_fail += 1

        t0 = time.perf_counter()
        with open(obj_path, "wb") as f:
            f.write(blob)
        file_hash = hashlib.sha256(blob).digest()
        cloud_ms = (time.perf_counter() - t0) * 1000

        ops = [
            ("direct_onchain", C["direct_onchain"].functions.registerRawData(payload, "SensorNode"), 0.0, 0.0),
            ("hybrid_basic", C["hybrid_basic"].functions.registerData(cid, "SensorNode"), enc_ms, ipfs_ms),
            ("hybrid_optimized", C["hybrid_optimized"].functions.registerData(digest, 0), enc_ms, ipfs_ms),
            ("provchain_style", C["provchain_style"].functions.recordProvenance(file_hash, "UPLOAD"), enc_ms, cloud_ms),
        ]
        random.shuffle(ops)
        trial_rows = {}
        for variant, fn, e_ms, off_ms in ops:
            gas, chain_ms = send_tx(w3, fn, deployer)
            row = {"variant": variant, "payload_type": kind, "payload_size": size, "trial": trial, "seq": seq,
                   "gas_used": gas, "enc_ms": round(e_ms, 3), "offchain_ms": round(off_ms, 3),
                   "chain_ms": round(chain_ms, 3), "total_ms": round(e_ms + off_ms + chain_ms, 3)}
            trial_rows[variant] = row
            rows.append(row)

        # ---- read path (after all writes of this trial), random order ----
        reads = ["direct_onchain", "hybrid_basic", "hybrid_optimized", "provchain_style"]
        random.shuffle(reads)
        for variant in reads:
            c = C[variant]
            rid = c.functions.recordCount().call()
            t0 = time.perf_counter()
            if variant == "direct_onchain":
                rec = c.functions.getRawRecord(rid).call({"from": deployer})
                chain_r = (time.perf_counter() - t0) * 1000
                off_r, dec_r, ok = 0.0, 0.0, bytes(rec[0]) == payload
            elif variant == "provchain_style":
                rec = c.functions.getRecord(rid).call({"from": deployer})
                chain_r = (time.perf_counter() - t0) * 1000
                t1 = time.perf_counter()
                with open(obj_path, "rb") as f:
                    got = f.read()
                off_r = (time.perf_counter() - t1) * 1000
                t2 = time.perf_counter()
                plain = aes_gcm_decrypt(got, key)
                dec_r = (time.perf_counter() - t2) * 1000
                ok = plain == payload and hashlib.sha256(got).digest() == bytes(rec[0])
            else:
                rec = c.functions.getDataRecord(rid).call({"from": deployer})
                chain_r = (time.perf_counter() - t0) * 1000
                cid_r = rec[0] if variant == "hybrid_basic" else digest_to_cid(rec[0])
                t1 = time.perf_counter()
                got = ipfs_cat(cid_r)
                off_r = (time.perf_counter() - t1) * 1000
                t2 = time.perf_counter()
                plain = aes_gcm_decrypt(got, key)
                dec_r = (time.perf_counter() - t2) * 1000
                ok = plain == payload
            if not ok:
                read_fail += 1
            r = trial_rows[variant]
            r["read_chain_ms"] = round(chain_r, 3)
            r["read_offchain_ms"] = round(off_r, 3)
            r["read_dec_ms"] = round(dec_r, 3)
            r["read_total_ms"] = round(chain_r + off_r + dec_r, 3)
            r["read_ok"] = int(ok)

        if seq % (len(conds) * 5) == 0:
            print("  round %d/%d done" % (trial, N_TRIALS))

    raw_path = os.path.join(HERE, "results_raw.csv")
    with open(raw_path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)

    order = ["direct_onchain", "hybrid_basic", "hybrid_optimized", "provchain_style"]
    summ = []
    print("\n" + "-" * 100)
    print("PART 1 SUMMARY (means; read path = contract read + download/file read + decryption)")
    print("-" * 100)
    for kind in PAYLOAD_TYPES:
        for size in PAYLOAD_SIZES:
            print("\n[payload=%s, %d B]" % (kind, size))
            print("%-17s %10s %8s %10s %9s %10s" % ("variant", "gas_mean", "gas_sd", "write_ms", "write_sd", "read_ms"))
            for v in order:
                sel = [r for r in rows if r["variant"] == v and r["payload_type"] == kind and r["payload_size"] == size]
                g = summarize([r["gas_used"] for r in sel])
                t = summarize([r["total_ms"] for r in sel])
                rd = summarize([r["read_total_ms"] for r in sel])
                print("%-17s %10.1f %8.1f %10.2f %9.2f %10.2f" % (v, g["mean"], g["sd"], t["mean"], t["sd"], rd["mean"]))
                summ.append({"variant": v, "payload_type": kind, "payload_size": size, "n": g["n"],
                             "gas_mean": round(g["mean"], 2), "gas_sd": round(g["sd"], 2),
                             "write_ms_mean": round(t["mean"], 2), "write_ms_sd": round(t["sd"], 2),
                             "write_ms_median": round(t["median"], 2), "write_ms_p95": round(t["p95"], 2),
                             "read_ms_mean": round(rd["mean"], 2), "read_ms_median": round(rd["median"], 2),
                             "read_ms_p95": round(rd["p95"], 2)})
    with open(os.path.join(HERE, "results_summary.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(summ[0].keys()))
        w.writeheader()
        w.writerows(summ)
    total = len([r for r in rows if r["variant"] == "hybrid_optimized"])
    print("\nCID digest round-trip: %d/%d lossless" % (total - rt_fail, total))
    print("End-to-end read-back integrity (decrypted == original): %d/%d ok" % (len(rows) - read_fail, len(rows)))


# ----------------------------------------------------------------------------
def main():
    w3 = connect()
    deployer = w3.eth.accounts[0]
    print("Ganache client : %s" % w3.client_version)
    print("Kubo IPFS      : %s" % ipfs_version())
    part1(w3, deployer)
    if "all" not in sys.argv[1:]:
        print("\nSaved: results_raw.csv, results_summary.csv in %s" % HERE)
        print("Send me the console output plus both CSV files.")
        return

    abl_rows, abl_summary = [], []
    abl_summary += gas_suite(w3, deployer, False, N_ABLATION, abl_rows, "PART 2  Gas ablation")
    abl_summary += gas_suite(w3, deployer, True, N_OPT_SENS, abl_rows, "PART 3  Optimizer sensitivity")
    with open(os.path.join(HERE, "ablation_raw.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(abl_rows[0].keys()))
        w.writeheader()
        w.writerows(abl_rows)
    with open(os.path.join(HERE, "ablation_summary.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(abl_summary[0].keys()))
        w.writeheader()
        w.writerows(abl_summary)
    print("\nSaved: results_raw.csv, results_summary.csv, ablation_raw.csv, ablation_summary.csv in %s" % HERE)
    print("Send me the console output plus all four CSV files.")


if __name__ == "__main__":
    main()
