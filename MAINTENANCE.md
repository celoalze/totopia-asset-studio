# Totopia Extractor - Architecture, Reverse Engineering & Maintenance Guide

This document is written for future developers, reverse engineers, and AI coding agents. It provides a complete technical specification of the Totopia package format (`JNFS` / `JNTE`), explains the internal mechanics of the extractor, and gives step-by-step diagnostic recipes to update the tool when future game patches change RVAs, encryption keys, or container formats.

---

## Table of Contents
1. [System Architecture Overview](#1-system-architecture-overview)
2. [File Format Specifications](#2-file-format-specifications)
   - [datas.info](#datasinfo)
   - [.idx Index Files](#idx-index-files)
   - [.data Archives & JNTE Chunk Container](#data-archives--jnte-chunk-container)
   - [Companion Resource Linking (.assets + .resS)](#companion-resource-linking-assets--ress)
3. [Native Decompression Engine (ByteDance Custom Zstandard)](#3-native-decompression-engine-bytedance-custom-zstandard)
4. [Audio Pipeline (Wwise + vgmstream)](#4-audio-pipeline-wwise--vgmstream)
5. [Future Patch Diagnostic & Fix Playbook](#5-future-patch-diagnostic--fix-playbook)
   - [Case 1: Game Updates and DLL Function RVAs Shift](#case-1-game-updates-and-dll-function-rvas-shift)
   - [Case 2: Encryption (AES / XOR / Salsa20) is Introduced](#case-2-encryption-aes--xor--salsa20-is-introduced)
   - [Case 3: Custom ZSTD Magic Header Changes](#case-3-custom-zstd-magic-header-changes)
   - [Case 4: Anti-Cheat / gpShell Blocks UnityPlayer.dll Loading](#case-4-anti-cheat--gpshell-blocks-unityplayerdll-loading)
   - [Case 5: Unity Engine Version Upgrades (TypeTree Mismatches)](#case-5-unity-engine-version-upgrades-typetree-mismatches)
6. [Automated Diagnostic Script](#6-automated-diagnostic-script)

---

## 1. System Architecture Overview

Totopia is built on **Unity 2022.3** (LTS) with an internal proprietary virtual file system developed by ByteDance called **JNFS** (*JiangNan File System*).

```
Game Directory (StreamingAssets)
│
├── datas\
│   ├── datas.info         # JSON manifest listing data and index files
│   ├── data.data          # Chunked archive 0
│   ├── data.idx           # Index and lookup table for archive 0
│   ├── data.1.data / .idx # Chunked archive 1 (Models, Textures)
│   └── ... up to data.11.data / .idx
│
├── patchEnv.data / .idx   # Environment serialized assets (.assets)
└── hotupdate.data / .idx  # C# hot update PE assemblies (managed by HybridCLR)
```

The extractor architecture in this repository:
- `bin/unity/`: Local runtime directory for a clean `UnityPlayer.dll` and `baselib.dll` (not tracked in Git; supplied by the user) enabling in-process C-level ZSTD decompression.
- `bin/audio/`: Local runtime directory for `vgmstream-cli.exe` (with all required audio decoders) and `bnkextr.exe` (not tracked in Git; supplied by the user) for automated Wwise conversion.
- `core/decompressor.py`: Direct C-level `ctypes` driver that loads `UnityPlayer.dll` from `bin/unity/`, `TOTOPIA_UNITYPLAYER_DLL`, or an auto-detected Totopia installation.
- `core/archive_parser.py`: Binary parser for `.idx` and `.data` archives.
- `core/asset_processor.py`: Uses `UnityPy` to parse Unity SerializedFiles, dynamically links companion `.resS` vertex/texture streams by offset proximity, and outputs `.obj` / `.png` / config files.
- `core/audio_converter.py`: Unpacks Wwise SoundBanks (`BKHD`) using `bnkextr.exe` and converts `.wem` streams to standard 16-bit 44.1kHz PCM `.wav` using `vgmstream-cli.exe` (both resolved from `bin/audio/` or `PATH`).
- `core/paths.py`: Portable path helpers (default `Output/` folder and Totopia installation auto-detection).
- `core/icons.py`: SVG vector icon renderer used by the PySide6 UI.
- `studio.py`: Totopia Asset Studio — PySide6 desktop app with asset library, VFS explorer, 3D/audio/texture viewers, and multi-threaded batch extractor.
- `cli.py` & `gui.py`: CLI and legacy Tkinter GUI interfaces.

---

## 2. File Format Specifications

### `datas.info`
Located in `StreamingAssets\datas.info`. It is a plain JSON array indexing all `.data` and `.idx` pairs along with their file sizes and MD5 hashes:
```json
{
  "datas": [
    { "name": "data.data", "size": 1613783155, "dataType": 0, "deliveryType": 0, "md5": "..." },
    { "name": "data.idx", "size": 1693528, "dataType": 0, "deliveryType": 0, "md5": "..." }
  ]
}
```

---

### `.idx` Index Files
Every `.idx` file consists of an 8-byte header followed by two tables:

#### 1. Header (8 bytes, Big-Endian)
| Offset | Type | Description |
|---|---|---|
| `0x00 - 0x03` | `uint32` | `count_sec2`: Number of records in Section 2 (Lookup Table, 24 bytes each) |
| `0x04 - 0x07` | `uint32` | `count_sec1`: Number of records in Section 1 (File Table, 28 bytes each) |

Total file size verification:
$$\text{FileSize} = 8 + (count\_sec1 \times 28) + (count\_sec2 \times 24)$$

#### 2. Section 1: File Table (`count_sec1` records, 28 bytes each)
| Offset | Type | Description |
|---|---|---|
| `0x00 - 0x0F` | `byte[16]` | Asset MD5 Hash |
| `0x10 - 0x13` | `uint32` (BE) | Offset in corresponding `.data` file |
| `0x14 - 0x17` | `uint32` (BE) | Stored Size (compressed size in `.data`) |
| `0x18 - 0x1B` | `uint32` (BE) | Original Size (uncompressed size) |

> **Note**: If `StoredSize == OriginalSize`, the data is stored raw (uncompressed).

#### 3. Section 2: Lookup Table (`count_sec2` records, 24 bytes each)
| Offset | Type | Description |
|---|---|---|
| `0x00 - 0x07` | `uint64` (BE) | `ResourceId` (64-bit DJB2 dual-hash of `path.lower()`) |
| `0x08 - 0x17` | `byte[16]` | Asset MD5 Hash pointing to Section 1 |

---

### `.data` Archives & `JNTE` Chunk Container

Blobs in `.data` files start either raw or with the `JNTE` container header:

```
[4 bytes: 'JNTE']
[4 bytes: num_chunks (uint32 BE)]
[Table of chunk descriptors: num_chunks * 9 bytes]
    ├── Chunk 0: [1 byte comp_type][4 bytes orig_sz BE][4 bytes comp_sz BE]
    ├── Chunk 1: [1 byte comp_type][4 bytes orig_sz BE][4 bytes comp_sz BE]
    └── ...
[Compressed Stream Chunk 0: comp_sz[0] bytes]
[Compressed Stream Chunk 1: comp_sz[1] bytes]
...
```

#### Compression Types:
- `0`: Raw uncompressed stream.
- `1`: LZ4 / LZ4HC.
- `2`: LZMA (5-byte header).
- `3`: ByteDance Custom Zstandard (ZSTD).

---

### Companion Resource Linking (`.assets` + `.resS`)

In Unity, serialized files (`.assets`) store object metadata (e.g. `Mesh`, `Texture2D`), while heavy vertex buffers and texture mipmaps are stored in companion `.resS` files referenced by `m_StreamData.path`.

#### Key Discovery:
In Totopia's `.data` archives, every `.assets` file that references a `.resS` is **physically followed by its companion `.resS` stream immediately adjacent in file offset order**:
$$\text{Offset}_{\text{resS}} \approx \text{Offset}_{\text{assets}} + \text{StoredSize}_{\text{assets}} + \text{alignment}$$

Our `AssetProcessor` sorts entries by offset, inspects the adjacent entry, and registers it into memory via `env.register_cab(name, EndianBinaryReader(io.BytesIO(ress_data)))`. This eliminates the need for temporary files and allows 100% in-memory extraction of complex 3D meshes and 2048x2048 textures.

---

## 3. Native Decompression Engine (ByteDance Custom Zstandard)

Standard Zstandard frames begin with magic number `0xFD2FB528` (`\x28\xb5\x2f\xfd`).

ByteDance altered the ZSTD magic number in their Unity engine build to:
```
0xFA4BF25C (Hex in Little Endian: 5C F2 4B FA)
```

Instead of reimplementing or monkey-patching the Zstandard decoder in Python, we hook directly into `UnityPlayer.dll` using `ctypes.WinDLL`.

### UnityPlayer.dll Function Signatures & RVAs:

#### Early Access (`<GameDir>\UnityPlayer.dll`):
- `ZSTD_createDCtx_advanced`: `Base + 0x1461920`
  ```c
  ZSTD_DCtx* ZSTD_createDCtx_advanced(ZSTD_customMem customMem /* 24 bytes zeroes */);
  ```
- `ZSTD_freeDCtx`: `Base + 0x1461AC0`
  ```c
  size_t ZSTD_freeDCtx(ZSTD_DCtx* dctx);
  ```
- `ZSTD_decompress_usingDict`: `Base + 0x1462350`
  ```c
  size_t ZSTD_decompress_usingDict(
      ZSTD_DCtx* dctx,
      void* dst, size_t dstCapacity,
      const void* src, size_t srcSize,
      const void* dict, size_t dictSize,
      size_t flags
  );
  ```

#### Steam Playtest / Release (`<GameDir>\UnityPlayer.dll`):
- `ZSTD_createDCtx_advanced`: `Base + 0x14667F0`
- `ZSTD_freeDCtx`: `Base + 0x1466990`
- `ZSTD_decompress_usingDict`: `Base + 0x1467220`

---

## 4. Audio Pipeline (Wwise + vgmstream)

Totopia uses **Audiokinetic Wwise** for all audio:
1. `BKHD` header: Wwise SoundBank file (`.bnk`).
2. `RIFF` / `WEM ` header: Wwise single audio stream (`.wem`).

### Conversion Workflow:
```
Extracted Audio Blob
    │
    ├── If starts with b'BKHD':
    │       ├── Save as .bnk in temp dir
    │       ├── Run bnkextr.exe (extracts .wem / .wav slices)
    │       └── Run vgmstream-cli.exe on each slice -> Output/audio/*.wav (16-bit PCM 44.1kHz)
    │
    └── If starts with b'RIFF':
            └── Run vgmstream-cli.exe directly -> Output/audio/*.wav
```

Tool paths used:
- `bnkextr.exe`: `bin/audio/bnkextr.exe` (fallback: `bnkextr` on `PATH`)
- `vgmstream-cli.exe`: `bin/audio/vgmstream-cli.exe` (fallback: `vgmstream-cli` on `PATH`)

If `vgmstream-cli` is not available, extracted `.wem` streams are copied as-is to `Output/audio/` so they can be converted manually later.

---

## 5. Future Patch Diagnostic & Fix Playbook

When the game updates, follow these exact procedures to update the tool:

### Case 1: Game Updates and DLL Function RVAs Shift

If `UnityPlayer.dll` is updated, the memory offsets (`0x1461920`, `0x1461AC0`, `0x1462350`) will change.

#### How to locate the new RVAs in under 30 seconds:
1. Run the automated locator script in `tools/find_rvas.py`:
   ```powershell
   python tools/find_rvas.py "D:\Path\To\New\UnityPlayer.dll"
   ```
2. Or locate manually with Python:
   - Search for ASCII string: `"ZSTD failed to decompress expect %d get %d, %s"`.
   - Find the single `lea rdx, [rip + disp32]` reference in `.text`.
   - Disassemble the 30 instructions immediately preceding the error log call:
     - The first call with a 24-byte zero struct is `ZSTD_createDCtx_advanced`.
     - The call taking `rcx, rdx, r8, r9` is `ZSTD_decompress_usingDict`.
     - The call taking `rcx` immediately after is `ZSTD_freeDCtx`.
3. Update the three RVAs in `JNTEDecompressor.__init__` in `core/decompressor.py`:
   ```python
   self._create_dctx = ctypes.CFUNCTYPE(...)(self.base_address + NEW_CREATE_RVA)
   self._free_dctx   = ctypes.CFUNCTYPE(...)(self.base_address + NEW_FREE_RVA)
   self._decompress_fn = ctypes.CFUNCTYPE(...)(self.base_address + NEW_DECOMPRESS_RVA)
   ```

---

### Case 2: Encryption (AES / XOR / Salsa20) is Introduced

If ByteDance enables package encryption in a release build:

#### Signs of encryption:
- `orig_sz` and `comp_sz` in `JNTE` do not decompress with ZSTD and report `Corruption detected`.
- Or `.data` files no longer start with `JNTE`.

#### How to find the AES / XOR Key:
1. Check `HybridCLR` assemblies first:
   - Inspect `<GameDir>\Totopia_Data\StreamingAssets\HybridCLR\JNGame.AssetsPipeline.Runtime.dll` (or `Totopia_EarlyAccess_Data` for Early Access).
   - Search for `JNFS`, `AES`, `Decrypt`, `Key`, or `Secret`.
2. Inspect `UnityPlayer.dll`:
   - Search for strings:
     - `JNEncodedFileWriter`
     - `JNFS`
     - `jnpackage_temp`
   - Look at the xrefs to `JNEncodedFileWriter` (around `0x18070A700`). The encryption/encoding function is called right before write and right after read.
   - If AES is used, look for the standard AES S-Box constant array starting with `0x63, 0x7C, 0x77, 0x7B, 0xF2, 0x6B, 0x6F, 0xC5...` in `.rdata`.
3. Add the decryption step in `core/decompressor.py` inside `decompress_blob()`:
   ```python
   # If stream is AES-CTR or AES-CBC encrypted:
   stream = aes_decrypt(stream, key=FOUND_KEY, iv=FOUND_IV)
   ```

---

### Case 3: Custom ZSTD Magic Header Changes

If ByteDance updates their custom ZSTD magic bytes:

1. Search `UnityPlayer.dll` for standard ZSTD skippable frame magic `0x184D2A50` (`50 2A 4D 18` in LE).
2. Right before `cmp eax, 0x184D2A50`, there is a check for the custom magic:
   ```assembly
   mov eax, dword ptr [rdx]
   cmp eax, 0xFA4BF25C          <--- THIS IS THE MAGIC NUMBER
   je  0x181466C88
   and eax, 0xfffffff0
   cmp eax, 0x184D2A50
   ```
3. Update `CUSTOM_ZSTD_MAGIC` in `core/decompressor.py`.

---

### Case 4: Anti-Cheat / `gpShell` Blocks `UnityPlayer.dll` Loading

In the Steam Playtest release, `UnityPlayer.dll` imports `gpShell.dll` (ByteDance Game Protector), which triggers Windows Error 1114 (`DLL initialization failed`) when loaded directly outside the game launcher.

#### Solutions:
1. **Use a clean `UnityPlayer.dll` from an Early Access installation** (32,433,664 bytes). It contains identical `JNFS` and ZSTD decompression routines but has **zero anti-cheat imports** and loads cleanly from Python. Copy it (together with `baselib.dll`) into `bin/unity/`, or point `TOTOPIA_UNITYPLAYER_DLL` at it. Do not commit this file to public repositories.
2. If only protected DLLs are available:
   - Patch `UnityPlayer.dll`'s `DllMain` entry point to `xor eax, eax; inc eax; ret` (`B8 01 00 00 00 C3`) so it returns `TRUE` without running `gpShell` initialization.

---

### Case 5: Unity Engine Version Upgrades (TypeTree Mismatches)

If Totopia upgrades from Unity 2022.3 to Unity 2023 / Unity 6:
1. Update `UnityPy`:
   ```powershell
   python -m pip install --upgrade UnityPy
   ```
2. If new engine structures are not yet supported by UnityPy:
   - Run the extractor with `--raw` to dump clean decompressed `.assets` and `.dat` entries (SerializedFiles are saved as `.assets`, companion resource streams as `.dat`).
   - Open them with the latest build of `AssetStudio` or `AssetRipper`.

---

## 6. Automated Diagnostic Script

A dedicated diagnostic tool is provided at `tools/find_rvas.py`. Run it anytime a game patch arrives:

```powershell
python tools/find_rvas.py "D:\Path\To\Totopia\UnityPlayer.dll"
```

If no path is given, the script tries `bin/unity/UnityPlayer.dll` first and then an auto-detected Totopia installation.

It will scan the PE sections, trace the instruction flow around the Zstandard error handler, and output the exact updated RVAs ready to be pasted into `core/decompressor.py`.
