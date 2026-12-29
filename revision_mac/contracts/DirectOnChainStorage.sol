// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

// Baseline contract used ONLY to measure the Gas cost of storing raw IoT
// telemetry directly on-chain, for a same-testbed, same-Ganache-instance,
// apples-to-apples comparison against IoTDataRegistry.sol's CID-only design.
// This contract is NOT part of the proposed framework; it exists purely to
// generate the "Direct On-Chain Storage (Baseline)" row of Table 2 from real
// measurements instead of an unsourced literature range.

contract DirectOnChainStorage {
    struct RawRecord {
        bytes payload;
        address owner;
        uint256 timestamp;
        string deviceType;
    }

    mapping(uint256 => RawRecord) private records;
    uint256 public recordCount;

    event RawDataRegistered(uint256 indexed dataId, address indexed owner, uint256 payloadSize, uint256 timestamp);

    function registerRawData(bytes memory _payload, string memory _deviceType) external returns (uint256) {
        recordCount++;
        records[recordCount] = RawRecord(_payload, msg.sender, block.timestamp, _deviceType);
        emit RawDataRegistered(recordCount, msg.sender, _payload.length, block.timestamp);
        return recordCount;
    }

    function getRawRecord(uint256 _dataId) external view returns (bytes memory, address, uint256, string memory) {
        RawRecord memory rec = records[_dataId];
        return (rec.payload, rec.owner, rec.timestamp, rec.deviceType);
    }
}
