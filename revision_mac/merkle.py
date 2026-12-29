"""Standard-library reference implementation, matching MerkleBatchRegistry.sol."""
import hashlib

def leaf(index, digest, owner, device_type):
    addr = bytes.fromhex(owner.removeprefix("0x"))
    if len(digest) != 32 or len(addr) != 20 or not 0 <= device_type <= 255:
        raise ValueError("invalid leaf fields")
    return hashlib.sha256(b"\x00" + index.to_bytes(32, "big") + digest + addr + bytes([device_type])).digest()

def parent(left, right):
    return hashlib.sha256(b"\x01" + left + right).digest()

def build(digests, owner, device_type=0):
    if not digests:
        raise ValueError("empty batch")
    levels = [[leaf(i, d, owner, device_type) for i, d in enumerate(digests)]]
    while len(levels[-1]) > 1:
        level = levels[-1]
        levels.append([parent(level[i], level[min(i+1, len(level)-1)]) for i in range(0, len(level), 2)])
    return levels

def proof(levels, index):
    if not 0 <= index < len(levels[0]):
        raise ValueError("invalid index")
    out = []
    for level in levels[:-1]:
        out.append(level[min(index ^ 1, len(level)-1)])
        index //= 2
    return out

def verify(root, index, digest, owner, device_type, siblings):
    h = leaf(index, digest, owner, device_type)
    for sib in siblings:
        h = parent(sib, h) if index & 1 else parent(h, sib)
        index >>= 1
    return index == 0 and h == root
