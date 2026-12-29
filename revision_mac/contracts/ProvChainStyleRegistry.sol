// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

// ProvChain-style provenance registry -- a comparison baseline, NOT the original ProvChain code.
//
// ProvChain (Liang et al., CCGRID 2017) keeps files in a cloud-storage service (ownCloud) and
// records a hashed provenance record (user, operation, file hash, timestamp) in blockchain
// transactions. This contract re-implements only that on-chain recording step as a plain,
// unoptimized Solidity registry so its Gas and latency can be measured on the same Ganache
// instance as the proposed designs.
//
// It deliberately has no access control and no decentralized off-chain storage: in the
// ProvChain design, access to the data is governed by the cloud provider, not by the contract.
contract ProvChainStyleRegistry {
    struct ProvRecord {
        bytes32 dataHash;
        address user;
        uint256 timestamp;
        string operation;
    }

    mapping(uint256 => ProvRecord) private records;
    uint256 public recordCount;

    event ProvenanceRecorded(uint256 indexed recordId, bytes32 dataHash, address indexed user, string operation, uint256 timestamp);

    function recordProvenance(bytes32 _dataHash, string memory _operation) external returns (uint256) {
        recordCount++;
        records[recordCount] = ProvRecord(_dataHash, msg.sender, block.timestamp, _operation);
        emit ProvenanceRecorded(recordCount, _dataHash, msg.sender, _operation, block.timestamp);
        return recordCount;
    }

    function getRecord(uint256 _recordId) external view returns (bytes32, address, uint256, string memory) {
        ProvRecord memory rec = records[_recordId];
        return (rec.dataHash, rec.user, rec.timestamp, rec.operation);
    }
}
