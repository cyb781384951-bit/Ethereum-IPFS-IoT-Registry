"""Run in package: python3 analyze.py [directory containing main_raw.csv]"""
from pathlib import Path
import pandas as pd,numpy as np,scipy.stats as st,hashlib,sys,json
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import FuncFormatter
here=Path(__file__).resolve().parent
root=Path(sys.argv[1]) if len(sys.argv)>1 else here/'results'/'20261229_193142_full_all'
out=here/'analysis_output'; out.mkdir(exist_ok=True)
V=['direct_onchain','provchain_style','hybrid_basic','hybrid_optimized','optimized_gated','optimized_gated_unique']
D,P,B,O,G,U=V
m,a,b=[pd.read_csv(root/(i+'_raw.csv')) for i in ['main','ablation','merkle']]
meta=json.loads((root/'manifest.json').read_text())
audit=[]
def check(x,desc):
 if not x: raise ValueError(desc)
 audit.append('PASS  '+desc)
check(meta['status']=='complete' and meta['mode']=='full' and meta['part']=='all' and meta['starting_block']==0,'complete run, fresh chain')
src=here/'revision_mac'
if not src.exists():src=here.parent/'revision_mac'
check(all(hashlib.sha256((src/k).read_bytes()).hexdigest()==val for k,val in meta['sources'].items()),'all 15 source hashes match the run manifest')
check(len(m)==1440 and len(a)==810 and len(b)==180 and (m.read_ok==1).all() and (m.cid_roundtrip_ok==1).all(),'1440 read-back flags and CID checks, 810 ablation rows and 180 batch/reference rows')
check(m.groupby(['trial','payload_type','payload_size','variant']).size().eq(1).all() and m.groupby('seq').size().eq(6).all() and m.groupby(['variant','payload_type','payload_size']).size().eq(30).all(),'30 rounds with six matched variants per input')
check(m.nonce_hex.nunique()==240 and m.cid_digest_hex.nunique()==240 and (m.nonce_hex.str.len()==32).all() and m.groupby('seq')[['nonce_hex','cid_digest_hex','trial','payload_type','payload_size']].nunique().eq(1).all().all(),'240 distinct nonces and digests, repeated only for matched variants')
check(np.allclose(m.total_ms,m.enc_ms+m.chain_ms+m.offchain_ms) and np.allclose(m.read_total_ms,m.read_chain_ms+m.read_offchain_ms+m.read_dec_ms),'write and read component sums')
check(m[m.variant.isin([B,O,G,U])].groupby('seq')[['enc_ms','offchain_ms']].nunique().eq(1).all().all(),'shared encryption and local IPFS times within trials')
check(a.groupby(['trial','optimizer']).input_digest_hex.nunique().eq(1).all() and a.groupby(['trial','optimizer']).size().eq(9).all(),'shared inputs for digest registries within ablation rounds')
batch=b[b.variant=='merkle_batch']
check(len(batch)==150 and batch.valid_proof_ok.eq(1).all() and batch.tampered_proof_rejected.eq(1).all() and np.allclose(b.gas_used/b.batch_size,b.gas_per_record),'Merkle registration accounting and 150 positive/negative flags')
txs=list(m.tx_hash)+list(a.tx_hash)+list(b.tx_hash)+list(batch.proof_verify_tx_hash)
check(len(txs)==len(set(txs))==2580,'2580 distinct measurement hashes')
for section,df in [('main',m),('ablation_on',a[a.optimizer=='on']),('ablation_off',a[a.optimizer=='off']),('merkle',b)]:
 deps=json.loads((root/(section+'_deployments.json')).read_text())
 for d in deps:
  txs.extend([d['deployment_tx'],d['warmup']['tx_hash']])
  if d['gateway_setup']:txs.append(d['gateway_setup']['tx_hash'])
  group=df[df.variant==('per_record' if section=='merkle' and d['variant']==O else d['variant'])]
  assert len(group) and group.contract.eq(d['address']).all()
check(len(txs)==len(set(txs))==meta['ending_block']==2638,'58 additional distinct setup hashes and matching contract addresses, count agrees with end block')
for name,df in [('main',m),('merkle',b),('ablation',a)]:
 sm=pd.read_csv(root/(name+'_summary.csv'))
 for _,r in sm.iterrows():
  x=df
  for k in sm.columns[:sm.columns.get_loc('metric')]: x=x[x[k]==r[k]]
  y=x[r.metric].dropna().to_numpy()
  assert len(y)==r.n and np.allclose([np.mean(y),np.std(y,ddof=1),np.median(y),np.quantile(y,.95,method='nearest'),min(y),max(y)],r[['mean','sd','median','p95','min','max']].astype(float),rtol=1e-9,atol=1e-8)
 check(True,f"{name}: all {len(sm)} summary rows recomputed")
def ci(x):
 y=np.asarray(x); mu=y.mean(); h=st.sem(y)*st.t.ppf(.975,len(y)-1)
 return [mu,mu-h,mu+h]
def holm(ps):
 i=np.argsort(ps); res=np.zeros(len(ps));res[i]=np.minimum(1,np.maximum.accumulate(np.array(ps)[i]*np.arange(len(ps),0,-1)));return res
stats=[]
for (name,size),s in list(m.groupby(['variant','payload_size']))+[((v,0),g) for v,g in m.groupby('variant')]:
 for k in ['gas_used','total_ms','chain_ms','read_total_ms','offchain_ms','enc_ms','read_offchain_ms','read_chain_ms','read_dec_ms']:
  x=s[k];stats.append([name,size,k,len(x),x.std(),x.median(),x.quantile(.95,interpolation='nearest'),*ci(s.groupby('trial')[k].mean())])
df=pd.DataFrame(stats,columns=['variant','bytes_0_is_pooled','metric','n_obs','sd_obs','median','p95','mean','round_ci_low','round_ci_high'])
df.to_csv(out/'main_by_size.csv',index=False)
pairs=[]; rounds=m.groupby(['trial','variant']).total_ms.mean().unstack()
for u,v in [(O,B),(G,O),(U,O),(U,G)]:
 x=rounds[u]-rounds[v]
 pairs.append([u,v,len(x),*ci(x),st.ttest_1samp(x,0).pvalue,st.wilcoxon(x).pvalue])
q=pd.DataFrame(pairs,columns=['first','second','n_rounds','delta_ms','ci_low','ci_high','p_t','p_wilcoxon'])
q['p_t_Holm']=holm(q.p_t);q['p_Wilcoxon_Holm']=holm(q.p_wilcoxon);q.to_csv(out/'paired_write.csv',index=False)
tests=[]
for v,g in m.groupby('variant'):
 z=g.groupby(['trial','payload_size']).total_ms.mean().unstack()
 types=g.groupby(['trial','payload_type']).total_ms.mean().unstack()
 tests.append([v,*st.friedmanchisquare(*z.T.values),*st.wilcoxon(types.json-types.random),*st.spearmanr(g.seq,g.chain_ms)])
q=pd.DataFrame(tests,columns=['variant','size_chi2','size_p','type_W','type_p','drift_rho','drift_p'])
for k in ['size','type','drift']:q[k+'_p_Holm']=holm(q[k+'_p'])
q.to_csv(out/'size_type_drift.csv',index=False)
z=a.groupby(['variant','optimizer']).gas_used.mean().unstack()
z['change_on_vs_off_pct']=100*(z.on/z.off-1)
z['on_vs_base_pct']=100*(z.on/z.on[B]-1)
z['on_vs_optimized_pct']=100*(z.on/z.on[O]-1)
z.to_csv(out/'ablation.csv')
for d in [m[m.variant==P],a[(a.variant==P)&(a.optimizer=='on')]]:
 assert (d.gas_used+12*d.calldata_zero_bytes).eq(121430).all()
pd.concat([m[m.variant==P].assign(run='main'),a[(a.optimizer=='on')&(a.variant==P)].assign(run='ablation')]).groupby(['run','calldata_zero_bytes','gas_used']).size().to_csv(out/'provchain_zero_bytes.csv')
r=b.groupby(['variant','batch_size']).mean(numeric_only=True)[['gas_used','gas_per_record','tree_build_ms','chain_ms','register_ms','proof_bytes','proof_verify_call_ms','proof_verify_tx_gas']]
r['if_one_paid_proof_per_record_gas']=r.gas_per_record+r.proof_verify_tx_gas
r.to_csv(out/'merkle.csv')
cost=[]
for name,gas in [(v,m[m.variant==v].gas_used.mean()) for v in [B,O,G,U]]+[('batch100_root_share',r.loc[('merkle_batch',100)].gas_per_record)]:
 for price in [5,20,50]:
  eth=gas*price*1e-9;cost.append([name,gas,price,eth,2500,eth*2500])
pd.DataFrame(cost,columns=['variant','gas_per_record','assumed_gwei','ETH_per_record','assumed_USD_per_ETH','USD_per_record']).to_csv(out/'illustrative_costs.csv',index=False)
(out/'checks.txt').write_text('\n'.join(audit)+'\nAll checks are local file consistency tests. They do not authenticate receipts against a live chain.\n')
plt.rcParams.update({'font.size':9.3,'font.family':'DejaVu Sans','axes.spines.top':False,'axes.spines.right':False,'axes.spines.left':False,'axes.spines.bottom':False,'axes.titleweight':'bold','axes.titlelocation':'left','axes.labelcolor':'#203348','xtick.color':'#27384a','ytick.color':'#27384a'})
colors=['#9d3c20','#52617d','#bd861b','#007364']; markers='os^D'
fig,axs=plt.subplots(1,3,figsize=(9.0,3.08))
for j,(ax,k,title) in enumerate(zip(axs,['gas_used','total_ms','read_total_ms'],['(a) Gas per write','(b) Write time (ms)','(c) Read time (ms)'])):
 for l,v in enumerate(V[:4]):
  y=df[(df.variant==v)&(df.metric==k)&(df.bytes_0_is_pooled>0)].sort_values('bytes_0_is_pooled')
  mu=y['mean'].values
  ax.errorbar([1,2,5,10],mu,yerr=mu-y.round_ci_low.values,marker=markers[l],c=colors[l],lw=1.55,ms=4.3,capsize=2,label=['Direct','ProvChain-style','Base','Optimized'][l])
 ax.set_xticks([1,2,5,10]);ax.set_xlim(.3,10.65);ax.set_xlabel('Payload (KiB)');ax.set_title(title,fontsize=10.5);ax.grid(axis='y',alpha=.28);ax.tick_params(length=0,pad=4)
 if j==0:ax.set_yscale('log');ax.set_ylim(5e4,1e7);ax.set_yticks([1e5,1e6,1e7],['100k','1M','10M']);ax.minorticks_off()
 else:ax.set_ylim(bottom=0)
fig.legend(*axs[0].get_legend_handles_labels(),loc='lower center',ncol=4,frameon=False)
fig.subplots_adjust(left=.072,right=.986,bottom=.31,top=.87,wspace=.36)
for ext in ['png','pdf']:fig.savefig(out/('Figure4.'+ext),dpi=400)
print('\n'.join(audit));print(z.to_string());print(q.to_string())
