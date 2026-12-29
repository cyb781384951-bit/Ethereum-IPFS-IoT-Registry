# Ethereum–IPFS registry experiment

The archived local run is in `results/20261229_193142_full_all`. Its 12 source data files are unchanged. The run manifest records the machine, versions, configuration, randomization seed and source hashes. The public testnet run is in `results/20261229_203026_sepolia`. The six archived files include the randomized sequence, transaction hashes, read-backs, Merkle evidence and receipt recheck. The test address is [visible on Sepolia](https://sepolia.etherscan.io/address/0x987Db74d87537Be4B0F2D44b09b5cF68ecea2533). No wallet file is included.

## Main results

| Network and measurement | String CID | Packed digest | Reduction | Root registration per record for 100 records |
| --- | ---: | ---: | ---: | ---: |
| Ganache, mean gas | 166,218 | 74,320.45 | 55.29% | 514.32 |
| Sepolia, mean gas | 695,238 | 251,459.6 | 63.83% | 1,405.52 |

Each comparison uses its own network baseline. Local write latency includes storage, whereas the Sepolia timer covers submission to first receipt only. The optimized Sepolia median was 7.27 seconds across ten writes. Root costs exclude proof retention, proof verification and batch formation. Test ETH fees are separate from the hypothetical USD calculations.


## Check the archived data offline

From this directory, run the following commands with Python 3. Only analyze.py requires third-party analysis packages. To install these in a separate environment, use `python3 -m pip install -r requirements-analysis.txt`. The archived analysis was produced with Python 3.12.16, pandas 2.2.3, NumPy 2.3.5, SciPy 1.17.0 and Matplotlib 3.10.8. Run without the Python optimization flag so that assertions are evaluated.

```sh
python3 revision_mac/validate_results.py results/20261229_193142_full_all
python3 analyze.py
python3 analyze_sepolia.py
```

The analysis scripts regenerate the local tables, Figure 4 and the Sepolia table in `analysis_output`. The file `validation.txt` records a successful check. File checks establish internal consistency, including offline Merkle proof recomputation. Direct verification against the original in-memory chain would require separate access to that chain.

## Locate the evidence

- Tables 2, 4 and 5 and Figure 4 use main_raw.csv. In main_by_size.csv, zero in the size column denotes pooling across sizes. The 60 observations per size and design come from two input types in 30 rounds. Matched inference uses 30 round means. The paired_write.csv difference is first minus second. Confidence intervals are pointwise. The t tests are primary and signed-rank tests are supplementary.
- Table 3 uses ablation_raw.csv. Each layout has 60 optimizer-off and 30 optimizer-on observations. The two settings have separate deployments. The file provchain_zero_bytes.csv records the calldata explanation for the two optimizer-on provenance means.
- Table 6 uses merkle_raw.csv. The 180 registration writes comprise 30 individual writes and 150 root writes. Each batch has a sampled proof in merkle_proofs.jsonl. The per-record total with one paid proof is a projection, using the measured verification cost of one sampled leaf per batch.
- Table 7 uses sepolia_raw.csv. The median_inclusion_ms field is time to first receipt, including RPC and one-second polling. The file analyze_sepolia.py checks the broadcast order, all 62 receipt rows, 50 read-backs, ten Merkle proofs and fee totals. Run `python3 recheck_rpc.py` from the repository root for an optional read-only online comparison of all 62 receipts via the same PublicNode service. Rate limits or outages can prevent a query. No wallet or key is needed. The run used IJIBC_Sepolia.py and the Public helper from sepolia_runner.py.
- The ETH and USD values in illustrative_costs.csv are hypothetical scenarios. Neither the fee levels nor the conversion rate constitute observations.
- Deployment, gateway setup and warm-up records are separate from measured transactions. The archive does not include secret keys or plaintext copies of the encrypted test objects. The read-back checks are recorded by the runner.

## Optional independent local rerun

Use a separate working copy and the benchmark versions in manifest.json. The collection environment used Python 3.14.0, Node 22.21.0, Kubo 0.43.0, Ganache 7.9.2 and Solidity 0.8.20. The benchmark dependencies are listed in revision_mac/requirements_original.txt. The Python solcx installation must have solc 0.8.20 installed. Use a dedicated local Kubo repository with the API on loopback port 5001.

From revision_mac, launch a fresh local Ganache with `bash start_ganache.command`. Start Kubo with `ipfs daemon` in another terminal. In a third terminal in revision_mac, run `bash run_local.command --mode check` followed by `bash run_local.command --mode full`. Start a fresh dedicated chain before the full run if a smoke run was performed. Do not share terminal logs containing local account secrets.

The runner writes a new timestamped directory below revision_mac/results. Pass that directory to both scripts above to check it in the working copy. Fresh encryption randomness, accounts and timing mean exact reproduction of hashes and latencies is not expected. The file legacy_v5.py provides imported helpers. For the public network, follow the separate protocol below.

## Optional Ethereum Sepolia rerun

Use the repository root as the starting directory. The local runner and the Solidity sources stay in revision_mac. With the original collection dependencies and solc 0.8.20 installed, run the following check in an interactive terminal.

```sh
cd revision_mac
python3 ../IJIBC_Sepolia.py
```

The script creates a new, encrypted, test-only account outside the repository and checks chain ID 11155111 at PublicNode. This step does not submit transactions. Use only free Ethereum Sepolia test funds and a unique password. Never share the keystore or use this address for real funds. All on-chain data will be public. The provider can observe the IP address and queries.

After funding, use `python3 ../IJIBC_Sepolia.py --run` from the same directory and review the transaction plan before confirming. Ten rounds randomize the order of five variants. Four individual records use the first synthetic digest of each round. The fifth write commits a root over 100 digests. There are five deployments, two role grants, five warm-ups and 50 measured registrations. The benchmark checks one record or proof after every measured transaction. Only the time from submission to receipt detection is measured, with one-second polling. Neither finality nor IPFS is timed. The compiler targets Shanghai. The public network may use different transaction pricing rules than the local node.

A completed run is checked again against the same RPC provider. Use `python3 ../IJIBC_Sepolia.py --verify results/RUN_DIRECTORY` for a read-only recheck of a completed run if the connection fails during that stage. Inspect broadcast attempts and public receipts before considering any retry of an interrupted submission. Never combine incomplete runs. Keep the encrypted account and all passwords outside the repository.
