// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

contract IoTDataRegistry {
    struct DataRecord { string ipfsHash; address owner; uint256 timestamp; string deviceType; }
    address public admin;
    mapping(uint256 => DataRecord) private records;
    uint256 public recordCount;
    mapping(address => bool) public authorizedUsers;

    event DataRegistered(uint256 indexed dataId, string ipfsHash, address indexed owner, uint256 timestamp);
    event AccessGranted(address indexed user);
    event AccessRevoked(address indexed user);

    modifier onlyAdmin() { require(msg.sender == admin, "Error: Only admin permitted"); _; }
    modifier onlyAuthorized() { require(authorizedUsers[msg.sender] || msg.sender == admin, "Error: Access denied"); _; }

    constructor() { admin = msg.sender; }

    function grantAccess(address _user) external onlyAdmin {
        authorizedUsers[_user] = true;
        emit AccessGranted(_user);
    }

    function revokeAccess(address _user) external onlyAdmin {
        authorizedUsers[_user] = false;
        emit AccessRevoked(_user);
    }

    function registerData(string memory _ipfsHash, string memory _deviceType) external returns (uint256) {
        recordCount++;
        records[recordCount] = DataRecord(_ipfsHash, msg.sender, block.timestamp, _deviceType);
        emit DataRegistered(recordCount, _ipfsHash, msg.sender, block.timestamp);
        return recordCount;
    }

    function getDataRecord(uint256 _dataId) external view onlyAuthorized
        returns (string memory, address, uint256, string memory) {
        DataRecord memory rec = records[_dataId];
        return (rec.ipfsHash, rec.owner, rec.timestamp, rec.deviceType);
    }
}
