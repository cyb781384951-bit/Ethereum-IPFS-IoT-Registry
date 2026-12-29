// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

// Storage-optimized variant of IoTDataRegistry.sol.
//
// Key optimization: a Kubo-generated CIDv0 (the "Qm..." 46-character string
// used throughout this paper) is the base58btc encoding of a 34-byte
// multihash: a constant 2-byte prefix (0x12, 0x20 -- meaning "sha2-256,
// 32 bytes") followed by the 32-byte SHA-256 digest itself. Because the
// prefix is identical for every CIDv0 produced by Kubo's default `ipfs add`,
// only the 32-byte digest carries information; the original 46-character
// CID can be losslessly reconstructed off-chain by prepending the fixed
// prefix and base58-encoding. We therefore store the digest as `bytes32`
// instead of the dynamic `string` used in IoTDataRegistry.sol.
//
// We additionally pack owner (address, 20 bytes), timestamp (uint40, 5
// bytes -- sufficient until year 36,812), and deviceType (a bounded enum,
// 1 byte) into a single 32-byte storage slot, since Solidity packs
// consecutively declared value types that jointly fit within one slot.
//
// Trade-off made explicit: deviceType is now a bounded enum rather than an
// arbitrary string. This assumes a known, finite taxonomy of IoT device
// classes agreed upon at deployment time -- reasonable for a fixed
// industrial deployment, but less flexible than the original design for
// heterogeneous, evolving device fleets. This trade-off is discussed in the
// manuscript alongside the measured Gas savings.

contract OptimizedIoTDataRegistry {
    enum DeviceType { Temperature, Humidity, Pressure, Motion, Other }

    struct DataRecord {
        bytes32 ipfsHashDigest; // 32-byte SHA-256 digest (slot 1)
        address owner;          // 20 bytes \
        uint40 timestamp;       //  5 bytes  } packed into slot 2 (26/32 bytes)
        DeviceType deviceType;  //  1 byte  /
    }

    address public admin;
    mapping(uint256 => DataRecord) private records;
    uint256 public recordCount;
    mapping(address => bool) public authorizedUsers;

    event DataRegistered(uint256 indexed dataId, bytes32 ipfsHashDigest, address indexed owner, uint256 timestamp);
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

    function registerData(bytes32 _ipfsHashDigest, DeviceType _deviceType) external returns (uint256) {
        recordCount++;
        records[recordCount] = DataRecord(_ipfsHashDigest, msg.sender, uint40(block.timestamp), _deviceType);
        emit DataRegistered(recordCount, _ipfsHashDigest, msg.sender, block.timestamp);
        return recordCount;
    }

    function getDataRecord(uint256 _dataId) external view onlyAuthorized
        returns (bytes32, address, uint256, DeviceType) {
        DataRecord memory rec = records[_dataId];
        return (rec.ipfsHashDigest, rec.owner, rec.timestamp, rec.deviceType);
    }
}
