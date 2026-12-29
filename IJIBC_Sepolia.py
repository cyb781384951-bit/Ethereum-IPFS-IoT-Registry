"""Run with Python 3 from the original revision_mac directory. No keys in the project.
Default is a read-only network check plus local test keystore creation. --run sends only after confirmation.
--verify PATH is read-only. A single run comprises 62 transactions on Ethereum Sepolia.
"""
from pathlib import Path
import csv, hashlib, json, os, sys, time, getpass, warnings, argparse, random, statistics, zipfile
from decimal import Decimal
from datetime import datetime, timezone

ROOT = Path.cwd()
STORE = Path.home()/".ijibc-sepolia"
WALLET = STORE/"test-only.json"
RUNLOG = STORE/"experiment-started.txt"
RPC = "https://ethereum-sepolia-rpc.publicnode.com"
CHAIN = 11155111
CAP = 5_000_000_000
LIMIT = 10**17
N = 10
SEED = 20261229
EXPECTED = {
    "contracts/Bytes32UnpackedRegistry.sol": "48257bfecbaeb367528ea0a004c7bf21cae1dc77eb2d2822fa0c53eef9a85ed5",
    "contracts/DirectOnChainStorage.sol": "93e287545f1b789ebec5575945312389e19d920a73b8e635f839f26a39491e30",
    "contracts/IoTDataRegistry.sol": "e1cd114a25853a4168aa715eb410c4c40951656fb68c77079cca9c0d9011262a",
    "contracts/MerkleBatchRegistry.sol": "2318ebf35fee19b1e7cacb254b0ebb942a0898c5730f12ca16433b02440164e2",
    "contracts/OptimizedGatedRegistry.sol": "318c13e8beb2a64e24a619933877185762f0fb2ee5db5af5a78f9b7de4797969",
    "contracts/OptimizedGatedUniqueRegistry.sol": "af12060001a4e735a4e64d17aa32bd750a6f1855cc96db1ecbd975fb5197ff2a",
    "contracts/OptimizedIoTDataRegistry.sol": "744a058366fd86d0aebbf8790134621fca855233868321b944707a3fbe1cb4ec",
    "contracts/ProvChainPackedRegistry.sol": "d539169c7c4d7e8a1219261af5669ae44a8c9e2895b1cb3bb15762321f14a70b",
    "contracts/ProvChainStyleRegistry.sol": "489153a73d619148246c542d116071bf955627b96e31b59ad50b858fec2c380e",
    "contracts/StringPackedRegistry.sol": "61a59c9dda9ba7d337f7bb96f0d1bb949a8f76eff594e98999ab0f0852587686",
    "legacy_v5.py": "3744d4c1e290fe9ca21b203b4cacace30bb67896be5f45364cfa3c8cc67946bb",
    "local_runner.py": "7824c9d62e4b8198d0dfa7d0b16171a2df17f12ac27fc2f8b049df2d76201244",
    "merkle.py": "5e8ad5ac3bb68f83f3e4cd0dc3ae2830519d92730dc084e13bb861a4f70e7f4d",
    "sepolia_runner.py": "f2c5546e6d51d4febe17d943dbe30e78d87471223c01442e54cc8e371b808db2",
    "validate_results.py": "a0ebbc918af9f220b6b450efe6c019519b804e4bbe4d3c4b7846b92c609e9003"
}

def need(ok, reason):
    if not ok:
        raise SystemExit(reason)

def prepare():
    for f, value in EXPECTED.items():
        path = ROOT/f
        need(path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest()==value,
             "请先进入原实验的 revision_mac 目录。缺少文件或内容有变化 "+f)
    sys.path.insert(0, str(ROOT))
    global s, Web3, Account, digest_to_cid, validate
    import sepolia_runner as s
    from web3 import Web3
    from eth_account import Account
    from legacy_v5 import digest_to_cid
    from validate_results import validate

def secret(prompt):
    need(sys.stdin.isatty(),"请直接在 Mac 终端运行，禁止使用输入重定向。")
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        return getpass.getpass(prompt)

def address():
    STORE.mkdir(mode=0o700,exist_ok=True)
    need(not STORE.is_symlink() and STORE.stat().st_uid==os.getuid(),"测试钱包目录权限异常")
    STORE.chmod(0o700)
    if not WALLET.exists():
        password=secret("给新测试钱包设置独立密码（至少 12 位，输入不显示） ")
        need(len(password)>=12 and password==secret("再次输入新密码 "),"密码过短或不一致，请重试")
        account=Account.create()
        data=Account.encrypt(account.key,password,kdf='scrypt')
        need(Account.from_key(Account.decrypt(data,password)).address==account.address,"本地加密钱包自检未通过")
        with WALLET.open('x') as f:
            json.dump(data,f)
    need(not WALLET.is_symlink() and WALLET.stat().st_mode & 0o077 == 0,"钱包文件权限异常")
    return Web3.to_checksum_address(json.loads(WALLET.read_text())['address'])

def connect():
    w=Web3(Web3.HTTPProvider(RPC, request_kwargs={"timeout":30}))
    need(w.eth.chain_id==CHAIN,"链 ID 不匹配。停止。")
    block=w.eth.get_block("latest")
    need(abs(time.time()-int(block.timestamp)) < 600,"最新区块时间异常，请检查网络和 Mac 时间。")
    print("Ethereum Sepolia  chain ID",CHAIN,"  block",block.number,"  base fee",Decimal(block.baseFeePerGas)/10**9,"Gwei")
    return w

def save(out,name,data):
    s.write_json(out/name,data)

def receipt_check(w,out):
    meta=json.loads((out/'manifest.json').read_text())
    need(meta['status']=='complete' and meta['chain_id']==CHAIN and w.eth.chain_id==CHAIN and meta['trials']==N,"此目录没有完整的 10 轮交易。请保留现场。")
    validate(out)
    with (out/'sepolia_raw.csv').open() as f:
        rows=list(csv.DictReader(f))
    attempts=[json.loads(l) for l in (out/'broadcast_attempts.jsonl').read_text().splitlines()]
    need(len(rows)==len(attempts)==62 and [x['tx_hash'] for x in rows]==[x['tx_hash'] for x in attempts],"广播记录或交易数异常")
    readbacks=[json.loads(l) for l in (out/'readbacks.jsonl').read_text().splitlines()]
    need([r['tx_hash'] for r in readbacks]==[r['tx_hash'] for r in rows if r['phase']=='measured'],"读回记录不完整")
    total=0
    verified=[]
    for i,row in enumerate(rows,1):
        r=w.eth.get_transaction_receipt(row['tx_hash'])
        dest=r.contractAddress if row['phase']=='deployment' else r.to
        need(Web3.to_hex(r.transactionHash)==row['tx_hash'] and r.status==1 and
             r['from'].lower()==meta['address'].lower() and dest.lower()==row['contract'].lower()
             and r.blockNumber==int(row['block']) and r.gasUsed==int(row['gas_used'])
             and r.effectiveGasPrice==int(row['effective_gas_price_wei'])
             and r.gasUsed*r.effectiveGasPrice==int(row['actual_fee_wei']),"回执不匹配 "+str(i))
        total+=int(row['actual_fee_wei'])
        verified.append(dict(tx_hash=row['tx_hash'],block_hash=Web3.to_hex(r.blockHash),
            block=r.blockNumber,tx_index=r.transactionIndex,gas_used=r.gasUsed,
            price_wei=r.effectiveGasPrice,status=r.status,address=r['from'],destination=dest))
        if i%10==0: print("已核对回执",i,"/ 62",flush=True)
        time.sleep(0.15)
    need(total<=LIMIT,"费用异常")
    save(out,"receipt_recheck.json",dict(checked_utc=s.now(),total_fee_wei=total,receipts=verified))
    files=['manifest.json','broadcast_attempts.jsonl','readbacks.jsonl','sepolia_raw.csv','sepolia_summary.csv','receipt_recheck.json']
    target=out.with_name('IJIBC_'+out.name+'.zip')
    with zipfile.ZipFile(target.with_suffix('.zip.tmp'),'w',zipfile.ZIP_DEFLATED) as z:
        for name in files:
            need(not (out/name).is_symlink(),"文件路径异常")
            z.write(out/name,out.name+'/'+name)
    target.with_suffix('.zip.tmp').replace(target)
    print("核对完成，62 笔回执，50 次测量。测试币总费用",Decimal(total)/10**18)
    print("只上传这个结果包",target)

def measure(w,account,compiled,out):
    meta=dict(created_utc=s.now(),status='running',network="Ethereum Sepolia",chain_id=CHAIN,
        address=account.address,trials=N,optimizer='on',optimizer_runs=200,solc=s.SOLC,evm_target='shanghai',
        batch_size=100,seed=SEED,starting_block=w.eth.block_number,fee_cap_gwei=5,max_test_eth="0.1",
        rpc_provider='PublicNode',receipt_poll_s=1,planned_measured_writes=50,
        source_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),sources=EXPECTED,
        scope="Synthetic digests. Send-to-first-receipt time includes polling and RPC. No finality or remote IPFS measurement.")
    save(out,"manifest.json",meta)
    try:
        with s.CSVLog(out/'sepolia_raw.csv',s.FIELDS) as log, (out/'broadcast_attempts.jsonl').open('x') as pending, (out/'readbacks.jsonl').open('x') as reads:
            pub=s.Public(w,account,CAP,LIMIT,log,pending)
            contracts={}
            for v in s.VARIANTS:
                abi,code=compiled[v]
                r=pub.tx(w.eth.contract(abi=abi,bytecode=code).constructor(),v,"deployment",0)
                c=w.eth.contract(address=r.contractAddress,abi=abi)
                contracts[v]=c
                if s.SPECS[v][3]:
                    pub.tx(c.functions.addGateway(account.address),v,"gateway_setup",0,c.address)
                pub.tx(getattr(c.functions,s.SPECS[v][2])(*s.warm_args(v)),v,"warmup",0,c.address)
            rng=random.Random(SEED)
            for trial in range(1,N+1):
                ds=[os.urandom(32) for _ in range(100)]
                d=ds[0]
                order=list(s.VARIANTS)
                rng.shuffle(order)
                for v in order:
                    c=contracts[v]
                    extra={}
                    if v=="merkle_batch":
                        tree=s.build(ds,account.address)
                        root=tree[-1][0]
                        r=pub.tx(c.functions.registerBatch(root,100),v,'measured',trial,c.address,100,root.hex())
                        rid=c.events.BatchRegistered().process_receipt(r)[0]['args']['batchId']
                        siblings=s.proof(tree,0)
                        need(bytes(c.functions.roots(rid).call())==root and
                             c.functions.verifyRecord(rid,0,d,account.address,0,siblings).call(),"Merkle 读回失败")
                        extra=dict(digests=[x.hex() for x in ds],siblings=[x.hex() for x in siblings],root=root.hex(),index=0)
                    else:
                        args=s.args_for(v,b'',d,digest_to_cid(d),d)
                        r=pub.tx(c.functions.registerData(*args),v,'measured',trial,c.address,1,d.hex())
                        rid=c.events.DataRegistered().process_receipt(r)[0]['args']['dataId']
                        rec=c.functions.getDataRecord(rid).call({'from':account.address})
                        need(rec[0]==args[0] and rec[1].lower()==account.address.lower() and rec[3]==args[1],"记录读回失败")
                    reads.write(json.dumps(dict(trial=trial,variant=v,id=rid,digest=d.hex(),
                        tx_hash=Web3.to_hex(r.transactionHash),read_ok=True,**extra))+'\n')
                    reads.flush()
                print("Sepolia round",trial,"/",N,flush=True)
        with (out/'sepolia_raw.csv').open() as f:
            rows=[row for row in csv.DictReader(f) if row['phase']=='measured']
        with s.CSVLog(out/'sepolia_summary.csv',['variant','batch_size','n','mean_gas','median_inclusion_ms','mean_actual_fee_test_eth']) as log:
            for v in s.VARIANTS:
                group=[r for r in rows if r['variant']==v]
                log.add(dict(variant=v,batch_size=group[0]['batch_size'],n=len(group),
                    mean_gas=statistics.mean(int(r['gas_used']) for r in group),
                    median_inclusion_ms=statistics.median(float(r['send_to_receipt_ms']) for r in group),
                    mean_actual_fee_test_eth=str(statistics.mean(Decimal(r['actual_fee_test_eth']) for r in group))))
        meta.update(status='complete',ending_block=w.eth.block_number)
    except BaseException as e:
        meta.update(status='incomplete',error_type=type(e).__name__)
        print("实验中断，请保留日志，勿重新发送。")
        raise
    finally:
        meta.update(finished_utc=s.now())
        save(out,"manifest.json",meta)
        print("结果目录",out)
    print("发送已完成。正在重新查询回执，网络故障时可用 --verify 加结果目录重查，无需重发。")
    receipt_check(w,out)

def main():
    os.umask(0o077)
    ap=argparse.ArgumentParser()
    mode=ap.add_mutually_exclusive_group()
    mode.add_argument("--run",action='store_true')
    mode.add_argument("--verify",type=Path)
    a=ap.parse_args()
    prepare()
    if a.verify:
        return receipt_check(connect(),a.verify.resolve())
    compiled={v:s.compile_variant(v,True) for v in s.VARIANTS}
    print("已核对原始源码并编译 5 个合约。")
    addr=address()
    print("测试专用公开地址",addr,flush=True)
    w=connect()
    balance=w.eth.get_balance(addr)
    print("Sepolia ETH 余额",Decimal(balance)/10**18,flush=True)
    if not a.run:
        print("检查结束。未发送交易。仅向上面的地址领取免费 Sepolia ETH。")
        return
    need(not RUNLOG.exists(),"已有启动记录，请先核查原结果，禁止重复发送。")
    need(w.eth.get_transaction_count(addr,'pending')==0,"新测试账户已有发送记录，请先检查。")
    need(balance>0,"请先领取免费测试币。")
    need(int(w.eth.get_block('latest').baseFeePerGas)+10**9<=CAP,"测试网当前费用超过上限，稍后再检查。")
    print("计划公开 5 次部署、2 次授权、5 次预热、50 次登记。每笔价格上限 5 Gwei，总上限 0.1 Sepolia ETH。只用合成数据。")
    print("链上地址和交易公开且不可撤回。余额不足或网络超时会停止。")
    if input("确认运行请输入 SEPOLIA，其他输入退出 ").strip()!='SEPOLIA':
        return
    account=Account.from_key(Account.decrypt(json.loads(WALLET.read_text()),secret("输入本机测试钱包密码 ")))
    need(account.address==addr,"地址异常")
    out=ROOT/'results'/(datetime.now().strftime('%Y%m%d_%H%M%S')+'_sepolia')
    out.mkdir(parents=True,exist_ok=False)
    with RUNLOG.open('x') as f:
        f.write(out.name)
    measure(w,account,compiled,out)

if __name__=='__main__':
    try:
        main()
    except KeyboardInterrupt:
        print("已取消。如已发送交易，保留原记录，勿重发。")
        sys.exit(1)
    except Exception as e:
        print("停止", type(e).__name__, "请只反馈错误类型和最后的进度。切勿提供密码或钱包文件。")
        sys.exit(1)
