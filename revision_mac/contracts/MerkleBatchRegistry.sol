// SPDX-License-Identifier: MIT
pragma solidity 0.8.20;

// Root-only comparison baseline. Unlike the per-record registry, this does not
// expose individual CIDs/metadata by record ID. Proofs and leaf metadata stay off chain.
contract MerkleBatchRegistry {
    uint256 public batchCount;
    mapping(uint256 => bytes32) public roots;
    event BatchRegistered(uint256 indexed batchId, bytes32 root, address indexed submitter, uint256 leafCount);

    function registerBatch(bytes32 root, uint256 leafCount) external returns (uint256 id) {
        require(leafCount > 0, "empty batch");
        id = ++batchCount;
        roots[id] = root;
        emit BatchRegistered(id, root, msg.sender, leafCount);
    }

    // SHA-256, ordered binary tree, 0x00/0x01 domain separation.
    // This verifies committed leaf data, not device origin or writer authorization.
    function verifyRecord(uint256 batchId, uint256 index, bytes32 digest, address owner,
                          uint8 deviceType, bytes32[] calldata siblings) external view returns (bool) {
        if (batchId == 0 || batchId > batchCount) return false;
        bytes32 h = sha256(abi.encodePacked(bytes1(0x00), index, digest, owner, deviceType));
        for (uint256 i = 0; i < siblings.length; ++i) {
            if ((index & 1) == 0) {
                h = sha256(abi.encodePacked(bytes1(0x01), h, siblings[i]));
            } else {
                h = sha256(abi.encodePacked(bytes1(0x01), siblings[i], h));
            }
            index >>= 1;
        }
        return index == 0 && h == roots[batchId];
    }
}
