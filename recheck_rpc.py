"""Read-only receipt check against the canonical Ethereum Sepolia RPC. No private key."""
import json,time,urllib.request
from pathlib import Path
base=Path(__file__).resolve().parent
root=base/'results/20261229_203026_sepolia'
endpoint='https://ethereum-sepolia-rpc.publicnode.com'
def call(params):
    request=urllib.request.Request(endpoint,data=json.dumps(params).encode(),headers={'Content-Type':'application/json'})
    with urllib.request.urlopen(request,timeout=40) as response:
        return json.load(response)
def query(method,params,n=1):
    return dict(jsonrpc='2.0',id=n,method=method,params=params)
def require(value,msg):
    if not value:raise ValueError(msg)
def get_batch(items):
    for n in range(3):
        try:
            result=call(items if len(items)>1 else items[0])
            if type(result)==dict:result=[result]
            values={e['id']:e['result'] for e in result}
            if all(values.get(r['id']) for r in items):return [values[r['id']] for r in items]
        except Exception as err: print('RPC retry',type(err).__name__,flush=True)
        if len(items)>1:
            k=len(items)//2
            return get_batch(items[:k])+get_batch(items[k:])
        time.sleep(2+n)
    raise RuntimeError('Missing RPC reply for request '+str(items[0]['id']))
def check():
    require(int(call(query('eth_chainId',[]))['result'],16)==11155111,'Wrong network')
    records=json.loads((root/'receipt_recheck.json').read_text())['receipts']
    require(len(records)==len({r['tx_hash'] for r in records})==62,'Invalid receipt set')
    for off in range(0,62,10):
        group=records[off:off+10]
        raw=get_batch([query('eth_getTransactionReceipt',[r['tx_hash']],i+off+1) for i,r in enumerate(group)])
        for r,x in zip(group,raw):
            for k,name in [('transactionHash','tx_hash'),('blockHash','block_hash'),('from','address')]:
                require(x[k].lower()==r[name].lower(),k+' mismatch '+r['tx_hash'])
            require((x['contractAddress'] or x['to']).lower()==r['destination'].lower(),'destination mismatch')
            for k,name in [('blockNumber','block'),('transactionIndex','tx_index'),('gasUsed','gas_used'),('effectiveGasPrice','price_wei'),('status','status')]:
                require(int(x[k],16)==r[name],k+' mismatch '+r['tx_hash'])
        print('Matched',off+len(group),'of 62 public receipts',flush=True)
        time.sleep(.4)
if __name__=='__main__':check()
