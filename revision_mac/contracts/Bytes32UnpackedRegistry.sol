// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

// Ablation variant B: 32-byte digest (like the optimized variant) but NO struct packing.
// Together with StringPackedRegistry it separates the two techniques of the optimized variant.
contract Bytes32UnpackedRegistry {
    struct DataRecord { bytes32 ipfsHashDigest; address owner; uint256 timestamp; string deviceType; }

    mapping(uint256 => DataRecord) private records;
    uint256 public recordCount;

    event DataRegistered(uint256 indexed dataId, bytes32 ipfsHashDigest, address indexed owner, uint256 timestamp);

    function registerData(bytes32 _digest, string memory _deviceType) external returns (uint256) {
        recordCount++;
        records[recordCount] = DataRecord(_digest, msg.sender, block.timestamp, _deviceType);
        emit DataRegistered(recordCount, _digest, msg.sender, block.timestamp);
        return recordCount;
    }

    function getDataRecord(uint256 _dataId) external view returns (bytes32, address, uint256, string memory) {
        DataRecord memory rec = records[_dataId];
        return (rec.ipfsHashDigest, rec.owner, rec.timestamp, rec.deviceType);
    }
}
