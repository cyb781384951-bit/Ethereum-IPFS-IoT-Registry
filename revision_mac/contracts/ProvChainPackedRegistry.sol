// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

// Fair-baseline variant F: the ProvChain-style hash-anchoring record with the SAME packing
// technique as the optimized variant (user + uint40 timestamp + enum operation in one slot).
// Re-implementation for comparison, NOT the original ProvChain code.
contract ProvChainPackedRegistry {
    enum Operation { Upload, Read, Update, Delete }
    struct ProvRecord { bytes32 dataHash; address user; uint40 timestamp; Operation operation; }

    mapping(uint256 => ProvRecord) private records;
    uint256 public recordCount;

    event ProvenanceRecorded(uint256 indexed recordId, bytes32 dataHash, address indexed user, uint256 timestamp);

    function recordProvenance(bytes32 _dataHash, Operation _operation) external returns (uint256) {
        recordCount++;
        records[recordCount] = ProvRecord(_dataHash, msg.sender, uint40(block.timestamp), _operation);
        emit ProvenanceRecorded(recordCount, _dataHash, msg.sender, block.timestamp);
        return recordCount;
    }

    function getRecord(uint256 _recordId) external view returns (bytes32, address, uint256, Operation) {
        ProvRecord memory rec = records[_recordId];
        return (rec.dataHash, rec.user, rec.timestamp, rec.operation);
    }
}
