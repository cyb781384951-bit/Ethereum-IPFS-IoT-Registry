// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

// Ablation variant C: full string CID (like the base design) but WITH struct packing
// (owner + uint40 timestamp + enum device type share one slot).
contract StringPackedRegistry {
    enum DeviceType { Temperature, Humidity, Pressure, Motion, Other }
    struct DataRecord { string ipfsHash; address owner; uint40 timestamp; DeviceType deviceType; }

    mapping(uint256 => DataRecord) private records;
    uint256 public recordCount;

    event DataRegistered(uint256 indexed dataId, string ipfsHash, address indexed owner, uint256 timestamp);

    function registerData(string memory _ipfsHash, DeviceType _deviceType) external returns (uint256) {
        recordCount++;
        records[recordCount] = DataRecord(_ipfsHash, msg.sender, uint40(block.timestamp), _deviceType);
        emit DataRegistered(recordCount, _ipfsHash, msg.sender, block.timestamp);
        return recordCount;
    }

    function getDataRecord(uint256 _dataId) external view returns (string memory, address, uint256, DeviceType) {
        DataRecord memory rec = records[_dataId];
        return (rec.ipfsHash, rec.owner, rec.timestamp, rec.deviceType);
    }
}
