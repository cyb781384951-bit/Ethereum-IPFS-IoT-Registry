#!/bin/bash
set -euo pipefail
# Fresh dedicated in-memory blockchain. No persistent DB and no mainnet keys.
# Ganache may print GENERATED LOCAL-ONLY private keys; don't forward this terminal log.
exec npx --yes ganache@7.9.2 --server.host 127.0.0.1 --server.port 8547 --chain.chainId 1337 --chain.hardfork shanghai --miner.blockGasLimit 30000000 --wallet.totalAccounts 3 --wallet.defaultBalance 1000
