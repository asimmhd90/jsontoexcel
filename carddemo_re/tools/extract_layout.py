#!/usr/bin/env python3
"""Recover CBACT01C's structure from the shipped Micro Focus .so.

This is the tool that produced the constants in ``cbact01c.py``. Point it at
``loadlib/CBACT01C.so`` (from ``samples/m2/mf/CardDemo_runtime.zip``) and it
prints the paragraph table, the literal pool, and the ACCOUNT-RECORD layout
inferred from the moves in 1100-DISPLAY-ACCT-RECORD.

Needs binutils (``objdump``, ``nm``) on PATH. Read-only; it never runs the
binary, which would require the proprietary Micro Focus runtime anyway.
"""

import argparse
import re
import subprocess
import sys
from typing import Dict, List, Tuple

# Where the compiler parks each data area. These symbol names are emitted by
# the Micro Focus code generator and are present in every CardDemo .so.
SYMBOLS = ("constant_data", "static_data", "bss_data", "ro_data")

MOVE_ALPHANUMERIC = "_tMc0601"      # MOVE, alphanumeric, with length in %rdx


def run(*cmd: str) -> str:
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        sys.exit(f"{cmd[0]} failed: {result.stderr.strip()}")
    return result.stdout


def read_symbols(path: str) -> Tuple[Dict[str, int], List[Tuple[int, str]]]:
    """Return the data-area symbols and the ordered paragraph list."""
    areas: Dict[str, int] = {}
    paragraphs: List[Tuple[int, str]] = []
    for line in run("nm", "-n", path).splitlines():
        parts = line.split()
        if len(parts) != 3:
            continue
        addr, _, name = parts
        if name in SYMBOLS:
            areas[name] = int(addr, 16)
        elif ":" in name and not name.endswith(("0x0", "..cancel")):
            paragraphs.append((int(addr, 16), name.split(":", 1)[1]))
    return areas, paragraphs


def disassemble(path: str) -> List[Tuple[int, str]]:
    out = run("objdump", "-d", path)
    instructions = []
    for line in out.splitlines():
        m = re.match(r"\s*([0-9a-f]+):\s+(?:[0-9a-f]{2} )+\s*\t(.*)$", line)
        if m:
            instructions.append((int(m.group(1), 16), m.group(2).strip()))
    return instructions


def load_section(path: str, name: str) -> Tuple[int, bytes]:
    """Return (virtual address, bytes) for a section, via its file offset."""
    for line in run("readelf", "-S", "-W", path).splitlines():
        m = re.search(r"\s" + re.escape(name) + r"\s+\w+\s+([0-9a-f]+)\s+"
                      r"([0-9a-f]+)\s+([0-9a-f]+)", line)
        if m:
            addr, offset, size = (int(g, 16) for g in m.groups())
            with open(path, "rb") as fh:
                fh.seek(offset)
                return addr, fh.read(size)
    sys.exit(f"section {name} not found")


def text_at(blob: bytes, base: int, addr: int, length: int) -> str:
    raw = blob[addr - base: addr - base + length]
    return "".join(chr(b) if 32 <= b < 127 else "." for b in raw)


def moves_in(instructions, start: int, end: int):
    """Yield (address, source_area, source_offset, length) for each MOVE."""
    source = None
    length = None
    for addr, ins in instructions:
        if not start <= addr < end:
            continue
        m = re.match(r"lea\s+(-?0x[0-9a-f]+)\((%r1[34])\),%rdi", ins)
        if m:
            source = (m.group(2), int(m.group(1), 16))
            continue
        m = re.match(r"mov\s+\$(0x[0-9a-f]+),%edx", ins)
        if m:
            length = int(m.group(1), 16)
            continue
        if MOVE_ALPHANUMERIC in ins and source is not None:
            yield addr, source[0], source[1], length
            source = length = None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", help="path to CBACT01C.so")
    args = parser.parse_args()

    areas, paragraphs = read_symbols(args.binary)
    instructions = disassemble(args.binary)
    ro_base, ro = load_section(args.binary, ".rodata")

    print("== paragraphs ==")
    for addr, name in paragraphs:
        print(f"  {addr:#08x}  {name}")

    const = areas["constant_data"]
    bss = areas["bss_data"]
    print(f"\n== data areas ==\n  constant_data {const:#x}\n  bss_data      {bss:#x}")

    display = next((a for a, n in paragraphs if "DISPLAY-ACCT-RECORD" in n), None)
    if display is None:
        print("\nno DISPLAY paragraph found", file=sys.stderr)
        return 1
    following = [a for a, _ in paragraphs if a > display]
    end = following[0] if following else max(a for a, _ in instructions)

    print("\n== 1100-DISPLAY-ACCT-RECORD ==")
    layout = []
    label = None
    for addr, area, offset, length in moves_in(instructions, display, end):
        if area == "%r14":                     # literal pool
            label = text_at(ro, ro_base, const + offset, length)
            print(f"  {addr:#08x}  literal({length:>3}) {label!r}")
        else:                                  # working storage
            layout.append((label, offset, length))
            print(f"  {addr:#08x}  field  ({length:>3}) bss+{offset}")

    if not layout:
        return 1
    base = layout[0][1]
    print(f"\n== ACCOUNT-RECORD (base bss+{base}) ==")
    cursor = 0
    for label, offset, length in layout:
        rel = offset - base
        if rel > cursor:
            print(f"  {cursor:>3}  {rel - cursor:>3}  <not displayed>")
        name = (label or "").rstrip(" :") or "?"
        print(f"  {rel:>3}  {length:>3}  {name}")
        cursor = rel + length
    print(f"\n  displayed through offset {cursor}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
