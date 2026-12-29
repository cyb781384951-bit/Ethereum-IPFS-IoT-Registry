"""Offline consistency and paired schedule checks, Table 7 and fee scenarios. Standard library."""
from pathlib import Path
import csv, hashlib, json, math, random, statistics as stat
from decimal import Decimal as D
from revision_mac.merkle import build,proof,verify

base=Path(__file__).resolve().parent
root=base/'results'/'20261229_203026_sepolia'
out=base/'analysis_output'
out.mkdir(exist_ok=True)
def check(condition,message):
    if not condition: raise ValueError(message)
def rows(name):
    with (root/name).open(encoding='utf-8',newline='') as f:return list(csv.DictReader(f))
def lines(name):return [json.loads(x) for x in (root/name).read_text().splitlines()]
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
m=json.loads((root/'manifest.json').read_text())
check(m['status']=='complete' and m['network']=='Ethereum Sepolia' and m['chain_id']==11155111 and m['trials']==10 and m['batch_size']==100,'manifest')
check(m['source_sha256']==sha(base/'IJIBC_Sepolia.py') and all(sha(base/'revision_mac'/p)==v for p,v in m['sources'].items()),'source hashes')
raw=rows('sepolia_raw.csv')
summary=rows('sepolia_summary.csv')
rec=json.loads((root/'receipt_recheck.json').read_text())
attempts=lines('broadcast_attempts.jsonl')
reads=lines('readbacks.jsonl')
variants=['hybrid_basic','hybrid_optimized','optimized_gated','optimized_gated_unique','merkle_batch']
plan=[]
rng=random.Random(m['seed'])
for v in variants:
    plan.append((v,'deployment',0))
    if v.startswith('optimized_gated'):plan.append((v,'gateway_setup',0))
    plan.append((v,'warmup',0))
for t in range(1,11):
    order=list(variants)
    rng.shuffle(order)
    plan.extend((v,'measured',t) for v in order)
check(len(raw)==len(attempts)==len(rec['receipts'])==len(set(x['tx_hash'] for x in raw))==62,'transaction count')
check(len(reads)==50 and len(summary)==5,'missing rows')
addresses={}
total=0
measured=0
for (v,phase,t),r,a,c in zip(plan,raw,attempts,rec['receipts']):
    check((v,phase,t)==(r['variant'],r['phase'],int(r['trial']))==(a['variant'],a['phase'],a['trial']),'schedule')
    check(r['tx_hash']==a['tx_hash']==c['tx_hash'] and int(r['status'])==c['status']==1,'hash/status')
    if phase=='deployment':addresses[v]=r['contract']
    check(c['destination']==addresses[v]==r['contract'] and c['address']==m['address'],'addresses')
    check(m['starting_block']<int(r['block'])==c['block']<=m['ending_block'],'block')
    check(int(r['gas_used'])==c['gas_used'] and int(r['effective_gas_price_wei'])==c['price_wei'],'metering')
    check(math.isfinite(float(r['send_to_receipt_ms'])) and float(r['send_to_receipt_ms'])>0,'timer')
    fee=c['gas_used']*c['price_wei']
    check(fee==int(r['actual_fee_wei'])==D(r['actual_fee_test_eth'])*10**18,'fee')
    total+=fee
    if phase=='measured':measured+=fee
check(total==rec['total_fee_wei'] and len(set(addresses.values()))==5,'total')
digests={}
for r,item in zip(raw[12:],reads):
    t,v=item['trial'],item['variant']
    check((r['tx_hash'],r['variant'],int(r['trial']))==(item['tx_hash'],v,t) and item['read_ok'] and item['id']==t+1,'read-back')
    check(digests.setdefault(t,item['digest'])==item['digest'],'paired input')
    if v!='merkle_batch':
        check(int(r['batch_size'])==1 and item['digest']==r['digest_or_root_hex'],'digest')
    else:
        ds=[bytes.fromhex(x) for x in item['digests']]
        tree=build(ds,m['address'],0)
        sib=[bytes.fromhex(x) for x in item['siblings']]
        check(len(ds)==int(r['batch_size'])==100 and item['index']==0 and ds[0].hex()==item['digest'],'batch')
        check(tree[-1][0].hex()==item['root']==r['digest_or_root_hex'] and sib==proof(tree,0) and verify(tree[-1][0],0,ds[0],m['address'],0,sib),'proof')
check(len(set(digests.values()))==10,'unique inputs')
means=[]
with (out/'sepolia_table7.csv').open('w',newline='') as f:
    w=csv.writer(f)
    w.writerow(['variant','n','records_per_tx','mean_gas_tx','mean_gas_record','min_s','median_s','max_s','mean_fee_test_ETH_tx'])
    for v,s in zip(variants,summary):
        g=[x for x in raw[12:] if x['variant']==v]
        gas=stat.mean(D(x['gas_used']) for x in g)
        sec=[D(x['send_to_receipt_ms'])/1000 for x in g]
        cost=stat.mean(D(x['actual_fee_test_eth']) for x in g)
        n=int(g[0]['batch_size'])
        check(s['variant']==v and len(g)==int(s['n'])==10 and int(s['batch_size'])==n,'condition')
        check(gas==D(s['mean_gas']) and cost==D(s['mean_actual_fee_test_eth']) and abs(stat.median(sec)*1000-D(s['median_inclusion_ms']))<D('1e-8'),'summary')
        w.writerow([v,len(g),n,gas,gas/n,min(sec),stat.median(sec),max(sec),cost])
        means.append(gas)
print('PASS  62 receipts, 50 measured writes, 10 randomized rounds, 40 record reads and 10 reconstructed proof checks')
print('Measured fees, test ETH',D(measured)/10**18)
print('All fees including setup, test ETH',D(total)/10**18)
print('Reduction vs base, percent',100*(1-means[1]/means[0]))
print('Offline file audit only. Run recheck_rpc.py for public receipt queries.')
