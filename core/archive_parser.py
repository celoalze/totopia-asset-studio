"""
Totopia Extractor - Archive Parser
Parses .idx index files and accesses .data archives.
"""

import json
import os
import struct
import threading
from dataclasses import dataclass
from typing import Dict, Iterator, List, Optional, Tuple
from core.decompressor import JNTEDecompressor


@dataclass
class ArchiveEntry:
    index: int
    hash_hex: str
    offset: int
    stored_size: int
    orig_size: int
    resource_id: Optional[int] = None
    archive_name: str = ""


class TotopiaArchive:
    """
    Represents a single .idx / .data pair.
    """
    def __init__(self, idx_path: str, data_path: Optional[str] = None):
        self.idx_path = idx_path
        if data_path is None:
            data_path = os.path.splitext(idx_path)[0] + ".data"
        self.data_path = data_path
        self.archive_name = os.path.splitext(os.path.basename(idx_path))[0]

        if not os.path.exists(idx_path):
            raise FileNotFoundError(f"Index file not found: {idx_path}")
        if not os.path.exists(data_path):
            raise FileNotFoundError(f"Data file not found: {data_path}")

        self.entries: List[ArchiveEntry] = []
        self.hash_to_entry: Dict[str, ArchiveEntry] = {}
        self.resource_id_to_hash: Dict[int, str] = {}
        self._data_file = None
        self._read_lock = threading.Lock()

        self._parse_index()

    def _parse_index(self):
        with open(self.idx_path, 'rb') as f:
            buf = f.read()

        if len(buf) < 8:
            return

        # Header: count_sec2 (24-byte records), count_sec1 (28-byte records)
        c_sec2, c_sec1 = struct.unpack('>2I', buf[:8])

        # Section 1: file records (28 bytes each)
        sec1_offset = 8
        sec1_len = c_sec1 * 28
        sec1_bytes = buf[sec1_offset : sec1_offset + sec1_len]

        for i in range(c_sec1):
            chunk = sec1_bytes[i * 28 : (i + 1) * 28]
            h = chunk[:16].hex()
            offset, stored_sz, orig_sz = struct.unpack('>3I', chunk[16:28])

            entry = ArchiveEntry(
                index=i,
                hash_hex=h,
                offset=offset,
                stored_size=stored_sz,
                orig_size=orig_sz,
                archive_name=self.archive_name
            )
            self.entries.append(entry)
            self.hash_to_entry[h] = entry

        # Section 2: lookup records (24 bytes each: uint64 resource_id + 16 bytes hash)
        sec2_offset = sec1_offset + sec1_len
        sec2_len = c_sec2 * 24
        sec2_bytes = buf[sec2_offset : sec2_offset + sec2_len]

        for j in range(c_sec2):
            chunk = sec2_bytes[j * 24 : (j + 1) * 24]
            res_id = struct.unpack('>Q', chunk[:8])[0]
            h = chunk[8:24].hex()
            self.resource_id_to_hash[res_id] = h
            if h in self.hash_to_entry:
                self.hash_to_entry[h].resource_id = res_id

    def open(self):
        if self._data_file is None or self._data_file.closed:
            self._data_file = open(self.data_path, 'rb')
        return self

    def close(self):
        if self._data_file and not self._data_file.closed:
            self._data_file.close()
            self._data_file = None

    def __enter__(self):
        return self.open()

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()

    def read_raw(self, entry: ArchiveEntry) -> bytes:
        with self._read_lock:
            if self._data_file is None or self._data_file.closed:
                self.open()
            self._data_file.seek(entry.offset)
            return self._data_file.read(entry.stored_size)

    def read_decompressed(self, entry: ArchiveEntry, decompressor: JNTEDecompressor) -> bytes:
        raw_blob = self.read_raw(entry)
        return decompressor.decompress_blob(raw_blob)

    def iter_entries(self) -> Iterator[ArchiveEntry]:
        yield from self.entries


class TotopiaGameManager:
    """
    Locates and manages all archives across a Totopia installation.
    """
    def __init__(self, game_root: str):
        self.game_root = game_root
        self.streaming_assets = self._find_streaming_assets()
        self.datas_dir = os.path.join(self.streaming_assets, "datas")
        self.archives: Dict[str, TotopiaArchive] = {}
        self._load_archives()

    def _find_streaming_assets(self) -> str:
        candidates = [
            os.path.join(self.game_root, "Totopia_Data", "StreamingAssets"),
            os.path.join(self.game_root, "Totopia_EarlyAccess_Data", "StreamingAssets"),
            os.path.join(self.game_root, "StreamingAssets"),
        ]
        for c in candidates:
            if os.path.exists(c):
                return c
        raise FileNotFoundError(f"Could not find StreamingAssets in {self.game_root}")

    def _load_archives(self):
        # 1. Main 'datas' folder archives
        if os.path.exists(self.datas_dir):
            for f in sorted(os.listdir(self.datas_dir)):
                if f.endswith(".idx"):
                    idx_path = os.path.join(self.datas_dir, f)
                    try:
                        arch = TotopiaArchive(idx_path)
                        self.archives[arch.archive_name] = arch
                    except Exception as e:
                        print(f"Warning: could not load archive {f}: {e}")

        # 2. Standalone root archives in StreamingAssets (patchEnv, hotupdate)
        for extra in ["patchEnv", "hotupdate"]:
            idx_p = os.path.join(self.streaming_assets, f"{extra}.idx")
            data_p = os.path.join(self.streaming_assets, f"{extra}.data")
            if os.path.exists(idx_p) and os.path.exists(data_p):
                try:
                    arch = TotopiaArchive(idx_p, data_p)
                    self.archives[extra] = arch
                except Exception as e:
                    print(f"Warning: could not load standalone archive {extra}: {e}")

    def get_archive(self, name: str) -> Optional[TotopiaArchive]:
        return self.archives.get(name)

    def total_entries(self) -> int:
        return sum(len(a.entries) for a in self.archives.values())
