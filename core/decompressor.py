"""
Totopia Extractor - Core Decompressor
Handles JNTE custom Zstandard decompression via UnityPlayer.dll native routines.
Looks for UnityPlayer.dll in the local bin/unity/ directory, the
TOTOPIA_UNITYPLAYER_DLL environment variable, or an auto-detected Totopia install.
"""

import ctypes
import os
import struct
import threading
from typing import Optional

from core.paths import find_game_dirs, project_root


class JNTEDecompressor:
    """
    Decompresses ByteDance JNTE proprietary chunks using native UnityPlayer.dll routines.
    Thread-safe implementation with thread-local ZSTD decompression contexts.
    """
    MAGIC_JNTE = b'JNTE'
    CUSTOM_ZSTD_MAGIC = b'\x5c\xf2\x4b\xfa'  # 0xFA4BF25C in Little Endian

    def __init__(self, unity_player_path: Optional[str] = None):
        if unity_player_path is not None:
            candidates = [unity_player_path]
        else:
            candidates = []
            env_dll = os.environ.get("TOTOPIA_UNITYPLAYER_DLL", "").strip()
            if env_dll:
                candidates.append(env_dll)
            # Prioritize the self-contained local bin/unity/ directory
            candidates.append(os.path.join(project_root(), "bin", "unity", "UnityPlayer.dll"))
            for game_dir in find_game_dirs():
                candidates.append(os.path.join(game_dir, "UnityPlayer.dll"))
            candidates = [
                c for c in dict.fromkeys(candidates)
                if c and os.path.exists(c)
            ]
            if not candidates:
                raise FileNotFoundError(
                    "UnityPlayer.dll not found. Place it in bin/unity/, set TOTOPIA_UNITYPLAYER_DLL, "
                    "or point to a Totopia game folder that contains UnityPlayer.dll."
                )

        self.dll = None
        self._dll_dir_handles = []
        last_error: Optional[Exception] = None
        loaded_path = None

        for candidate in candidates:
            if not os.path.exists(candidate):
                last_error = FileNotFoundError(candidate)
                continue
            dll_dir = os.path.dirname(os.path.abspath(candidate))
            try:
                if hasattr(os, "add_dll_directory") and os.path.isdir(dll_dir):
                    self._dll_dir_handles.append(os.add_dll_directory(dll_dir))
                self.dll = ctypes.WinDLL(candidate)
                loaded_path = candidate
                break
            except OSError as exc:
                # e.g. WinError 1114 when gpShell blocks a protected DLL; try the next candidate
                last_error = exc
                self.dll = None

        if self.dll is None:
            tried = ", ".join(candidates)
            error = FileNotFoundError(f"Could not load UnityPlayer.dll (tried: {tried})")
            raise error from last_error

        self.unity_player_path = loaded_path
        self.base_address = self.dll._handle
        self._local = threading.local()

        # Function signatures in UnityPlayer:
        # ZSTD_createDCtx_advanced(customMem: 24 bytes zeroes)
        self._create_dctx = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_char_p)(
            self.base_address + 0x1461920
        )
        # ZSTD_freeDCtx(dctx)
        self._free_dctx = ctypes.CFUNCTYPE(ctypes.c_size_t, ctypes.c_void_p)(
            self.base_address + 0x1461AC0
        )
        # ZSTD_decompress_usingDict(dctx, dst, dstCapacity, src, srcSize, dict, dictSize, flags)
        self._decompress_fn = ctypes.CFUNCTYPE(
            ctypes.c_size_t,
            ctypes.c_void_p,
            ctypes.c_char_p,
            ctypes.c_size_t,
            ctypes.c_char_p,
            ctypes.c_size_t,
            ctypes.c_void_p,
            ctypes.c_size_t,
            ctypes.c_size_t
        )(self.base_address + 0x1462350)

    def _get_dctx(self):
        """Returns the thread-local reusable ZSTD decompression context."""
        if not hasattr(self._local, "dctx") or self._local.dctx is None:
            zero_mem = b'\x00' * 24
            self._local.dctx = self._create_dctx(zero_mem)
            if not self._local.dctx:
                raise RuntimeError("Failed to allocate ZSTD decompression context from UnityPlayer.dll")
        return self._local.dctx

    def __del__(self):
        if hasattr(self, '_local') and hasattr(self._local, 'dctx') and self._local.dctx and hasattr(self, '_free_dctx'):
            try:
                self._free_dctx(self._local.dctx)
                self._local.dctx = None
            except Exception:
                pass

    def decompress_blob(self, blob: bytes) -> bytes:
        """
        Decompresses a blob read from a .data archive.
        Format of JNTE:
          - 4 bytes: 'JNTE'
          - 4 bytes: num_chunks (Big Endian)
          - For each chunk (num_chunks * 9 bytes):
              - 1 byte: comp_type (0=none, 3=custom ZSTD)
              - 4 bytes: orig_size (Big Endian)
              - 4 bytes: comp_size (Big Endian)
          - Followed by compressed stream data for chunk 0, chunk 1, etc.
        """
        if not blob.startswith(self.MAGIC_JNTE):
            return blob

        if len(blob) < 8:
            return blob

        num_chunks = struct.unpack('>I', blob[4:8])[0]
        header_table_len = num_chunks * 9
        if len(blob) < 8 + header_table_len:
            return blob

        chunks_meta = []
        for i in range(num_chunks):
            chunk_hdr_offset = 8 + i * 9
            comp_type = blob[chunk_hdr_offset]
            orig_sz, comp_sz = struct.unpack('>2I', blob[chunk_hdr_offset + 1 : chunk_hdr_offset + 9])
            chunks_meta.append((comp_type, orig_sz, comp_sz))

        stream_offset = 8 + header_table_len
        decompressed_parts = []

        for comp_type, orig_sz, comp_sz in chunks_meta:
            stream = blob[stream_offset : stream_offset + comp_sz]
            stream_offset += comp_sz

            if comp_type == 0:  # Raw uncompressed
                decompressed_parts.append(stream)
            elif comp_type == 3:  # Custom ZSTD
                dst_buf = ctypes.create_string_buffer(orig_sz + 1024)
                ret = self._decompress_fn(
                    self._get_dctx(),
                    dst_buf,
                    orig_sz,
                    stream,
                    len(stream),
                    None,
                    0,
                    0
                )
                if ret != orig_sz:
                    raise RuntimeError(f"Decompression size mismatch: expected {orig_sz}, got {ret}")
                decompressed_parts.append(dst_buf.raw[:ret])
            else:
                raise NotImplementedError(f"Unsupported compression type {comp_type}")

        return b''.join(decompressed_parts)
