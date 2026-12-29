// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

// Hardening variant H: variant G plus duplicate-digest rejection, so a digest that is already
// registered cannot be claimed again (copying / front-running someone else's CID fails).
contract OptimizedGatedUniqueRegistry {
    enum DeviceType { Temperature, Humidity, Pressure, Motion, Other }
    struct DataRecord { bytes32 ipfsHashDigest; address owner; uint40 timestamp; DeviceType deviceType; }

    address public admin;
    mapping(uint256 => DataRecord) private records;
    uint256 public recordCount;
    mapping(address => bool) public authorizedUsers;
    mapping(address => bool) public gateways;
    mapping(bytes32 => bool) private registered;

    event DataRegistered(uint256 indexed dataId, bytes32 ipfsHashDigest, address indexed owner, uint256 timestamp);
    event AccessGranted(address indexed user);
    event AccessRevoked(address indexed user);
    event GatewayAdded(address indexed gateway);
    event GatewayRemoved(address indexed gateway);

    modifier onlyAdmin() { require(msg.sender == admin, "Error: Only admin permitted"); _; }
    modifier onlyAuthorized() { require(authorizedUsers[msg.sender] || msg.sender == admin, "Error: Access denied"); _; }
    modifier onlyGateway() { require(gateways[msg.sender], "Error: Not a registered gateway"); _; }

    constructor() { admin = msg.sender; }

    function addGateway(address _gw) external onlyAdmin { gateways[_gw] = true; emit GatewayAdded(_gw); }
    function removeGateway(address _gw) external onlyAdmin { gateways[_gw] = false; emit GatewayRemoved(_gw); }
    function grantAccess(address _user) external onlyAdmin { authorizedUsers[_user] = true; emit AccessGranted(_user); }
    function revokeAccess(address _user) external onlyAdmin { authorizedUsers[_user] = false; emit AccessRevoked(_user); }

    function registerData(bytes32 _digest, DeviceType _deviceType) external onlyGateway returns (uint256) {
        require(!registered[_digest], "Error: Digest already registered");
        registered[_digest] = true;
        recordCount++;
        records[recordCount] = DataRecord(_digest, msg.sender, uint40(block.timestamp), _deviceType);
        emit DataRegistered(recordCount, _digest, msg.sender, block.timestamp);
        return recordCount;
    }

    function getDataRecord(uint256 _dataId) external view onlyAuthorized
        returns (bytes32, address, uint256, DeviceType) {
        DataRecord memory rec = records[_dataId];
        return (rec.ipfsHashDigest, rec.owner, rec.timestamp, rec.deviceType);
    }
}
