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

contract VaultTokenV2Safe is UUPS {
    mapping(address => uint256) public balanceOf;
    mapping(address => bool) public blocked;
    uint256 public totalSupply;
    uint256 public cap;

    function initialize(address owner_, uint256 supply) external initializer {
        _owner = owner_;
        _mint(owner_, supply);
    }
    function transfer(address to, uint256 amount) external returns (bool) {
        require(!blocked[msg.sender], "blocked");
        require(balanceOf[msg.sender] >= amount, "balance");
        balanceOf[msg.sender] -= amount;
        balanceOf[to] += amount;
        return true;
    }
    function mint(address to, uint256 amount) external onlyOwner { _mint(to, amount); }
    function setCap(uint256 c) external onlyOwner { cap = c; }
    function setBlocked(address who, bool yes) external onlyOwner { blocked[who] = yes; }
    function _mint(address to, uint256 amount) internal { totalSupply += amount; balanceOf[to] += amount; }
    function _authorizeUpgrade(address) internal override onlyOwner {}
}
