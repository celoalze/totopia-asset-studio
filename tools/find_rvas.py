"""
Totopia Extractor - Automated RVA & Magic Finder Tool
Scans any UnityPlayer.dll to locate custom ZSTD decompression RVAs and magic numbers.
Run this tool after game updates to automatically find new offsets.
"""

import os
import struct
import sys

import capstone
import pefile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core.paths import detect_game_dir


def find_rvas(dll_path: str):
    if not os.path.exists(dll_path):
        print(f"Error: File not found: {dll_path}")
        return

    print("==================================================")
    print("      TOTOPIA UnityPlayer.dll RVA LOCATOR         ")
    print("==================================================")
    print(f"Target DLL: {dll_path}")
    print(f"File Size : {os.path.getsize(dll_path):,} bytes\n")

    pe = pefile.PE(dll_path)
    with open(dll_path, "rb") as f:
        dll_bytes = f.read()

    # 1. Find target error string
    target_str = b"ZSTD failed to decompress expect %d get %d, %s"
    str_pos = dll_bytes.find(target_str)
    if str_pos == -1:
        print("Error: Could not find ZSTD error string in DLL.")
        return

    str_rva = pe.get_rva_from_offset(str_pos)
    print(f"[+] Found ZSTD error string at RVA: 0x{str_rva:X}")

    # 2. Find RIP-relative cross reference in .text
    text_sec = [s for s in pe.sections if b".text" in s.Name][0]
    xref_rva = None
    xref_raw = None

    for i in range(text_sec.PointerToRawData, text_sec.PointerToRawData + text_sec.SizeOfRawData - 4):
        disp = struct.unpack_from("<i", dll_bytes, i)[0]
        inst_end_rva = pe.get_rva_from_offset(i + 4)
        if inst_end_rva + disp == str_rva:
            xref_rva = inst_end_rva
            xref_raw = i
            break

    if not xref_rva:
        print("Error: Could not locate cross-reference to ZSTD error string.")
        return

    print(f"[+] Found reference at instruction end RVA: 0x{xref_rva:X}")

    # 3. Disassemble the 250 bytes preceding the error string
    md = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_64)
    start_raw = max(text_sec.PointerToRawData, xref_raw - 220)
    start_rva = pe.get_rva_from_offset(start_raw)
    code = dll_bytes[start_raw : xref_raw + 20]

    instructions = list(md.disasm(code, 0x180000000 + start_rva))

    calls = []
    for ins in instructions:
        if ins.mnemonic == "call":
            try:
                target_addr = int(ins.op_str, 16)
                target_rva = target_addr - 0x180000000
                calls.append((ins.address, target_rva))
            except Exception:
                pass

    if len(calls) < 3:
        print(f"Warning: Found only {len(calls)} calls in function window.")

    # In the decomp wrapper right before the error log:
    # call -5: ZSTD_createDCtx_advanced (0x1461920)
    # call -4: ZSTD_decompress_usingDict (0x1462350)
    # call -3: ZSTD_freeDCtx (0x1461AC0)
    # call -2: ZSTD_isError (0x1461A20)
    # call -1: ZSTD_getErrorName (0x1467670)
    create_dctx_rva = calls[-5][1] if len(calls) >= 5 else None
    decompress_rva = calls[-4][1] if len(calls) >= 4 else None
    free_dctx_rva = calls[-3][1] if len(calls) >= 3 else None

    # 4. Find custom ZSTD magic header
    # Search for standard skippable frame magic 0x184D2A50
    magic_pos = dll_bytes.find(b"\x50\x2a\x4d\x18")
    custom_magic = None
    if magic_pos != -1:
        # Check preceding bytes for cmp eax, <magic> (0x3D <magic4>) or (0x81 0xF8 <magic4>)
        window = dll_bytes[max(0, magic_pos - 32) : magic_pos]
        for w_idx in range(len(window) - 4):
            val = struct.unpack_from("<I", window, w_idx)[0]
            # If high bytes match custom pattern
            if (val & 0xFFFF0000) in (0xFA4B0000, 0xFA4C0000) or val == 0xFA4BF25C:
                custom_magic = val
                break

    print("\n==================================================")
    print("              DISCOVERED CONSTANTS                ")
    print("==================================================")
    if create_dctx_rva:
        print(f"ZSTD_createDCtx_advanced RVA : 0x{create_dctx_rva:X}")
    if decompress_rva:
        print(f"ZSTD_decompress_usingDict RVA: 0x{decompress_rva:X}")
    if free_dctx_rva:
        print(f"ZSTD_freeDCtx RVA            : 0x{free_dctx_rva:X}")
    if custom_magic:
        print(f"Custom ZSTD Magic Number     : 0x{custom_magic:08X} (bytes: {custom_magic.to_bytes(4, 'little').hex()})")

    print("\n--- Python Snippet for core/decompressor.py ---")
    print(f"self._create_dctx = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_char_p)(self.base_address + 0x{create_dctx_rva:X})")
    print(f"self._free_dctx = ctypes.CFUNCTYPE(ctypes.c_size_t, ctypes.c_void_p)(self.base_address + 0x{free_dctx_rva:X})")
    print(f"self._decompress_fn = ctypes.CFUNCTYPE(...)(self.base_address + 0x{decompress_rva:X})")
    print("==================================================\n")


if __name__ == "__main__":
    if len(sys.argv) > 1:
        target = sys.argv[1]
    else:
        # Try the bundled copy first, then any auto-detected Totopia installation
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        candidates = [os.path.join(here, "bin", "unity", "UnityPlayer.dll")]
        game_dir = detect_game_dir()
        if game_dir:
            candidates.append(os.path.join(game_dir, "UnityPlayer.dll"))
        target = next((c for c in candidates if os.path.exists(c)), None)

    if target:
        find_rvas(target)
    else:
        print("Usage: python tools/find_rvas.py <path_to_UnityPlayer.dll>")
