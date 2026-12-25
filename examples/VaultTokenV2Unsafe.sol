// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

/// Small self-contained UUPS token used by the demo and the tests.
abstract contract UUPS {
    bytes32 internal constant IMPL = 0x360894a13ba1a3210667c828492db98dca3e2076cc3735a920a3ca505d382bbc;
    address internal _owner;
    uint8 internal _version;

    modifier onlyOwner() { _checkOwner(); _; }
    modifier initializer() { require(_version == 0, "initialized"); _version = 1; _; }

    function owner() public view returns (address) { return _owner; }
    function _msgSender() internal view returns (address) { return msg.sender; }
    function _checkOwner() internal view { if (owner() != _msgSender()) revert("not owner"); }
    function _authorizeUpgrade(address) internal virtual;

    function upgradeToAndCall(address impl, bytes calldata data) external {
        _authorizeUpgrade(impl);
        bytes32 slot = IMPL;
        assembly { sstore(slot, impl) }
        if (data.length > 0) { (bool ok, ) = impl.delegatecall(data); require(ok); }
    }
}

contract VaultTokenV2Unsafe is UUPS {
    mapping(address => uint256) public balanceOf;
    mapping(address => bool) public blocked;
    uint256 public totalSupply;

    function initialize(address owner_, uint256 supply) external {
        _owner = owner_;
        _mint(owner_, supply);
    }
    function transfer(address to, uint256 amount) external returns (bool) {
        require(!blocked[msg.sender], "blocked");
        require(balanceOf[msg.sender] >= amount, "balance");
        uint256 fromBal = balanceOf[msg.sender];
        uint256 toBal = balanceOf[to];
        balanceOf[msg.sender] = fromBal - amount;
        balanceOf[to] = toBal + amount; // self-transfer creates tokens
        return true;
    }
    function mint(address to, uint256 amount) external { _mint(to, amount); }
    function setBlocked(address who, bool yes) external onlyOwner { blocked[who] = yes; }
    function _mint(address to, uint256 amount) internal { totalSupply += amount; balanceOf[to] += amount; }
    function _authorizeUpgrade(address) internal override onlyOwner {}
}
