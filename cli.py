"""
Totopia Extractor - Command Line Interface
Extracts Models, Textures, and Audio from Totopia game packages.
"""

import argparse
import os
import sys
import time
from core.decompressor import JNTEDecompressor
from core.archive_parser import TotopiaGameManager
from core.asset_processor import AssetProcessor
from core.audio_converter import AudioConverter
from core.paths import default_output_dir, detect_game_dir


def parse_args():
    parser = argparse.ArgumentParser(
        description="Totopia Asset Extractor - Extracts 3D models, textures, and audio from Totopia."
    )
    default_dir = detect_game_dir()

    parser.add_argument(
        "--game-dir",
        type=str,
        default=default_dir,
        help="Path to the Totopia game directory (auto-detected when omitted; "
             "can also be set via the TOTOPIA_GAME_DIR environment variable)."
    )
    parser.add_argument(
        "--out-dir",
        type=str,
        default=default_output_dir(),
        help="Directory to save extracted assets (default: Output/ next to the project)."
    )
    parser.add_argument(
        "--archive",
        type=str,
        default="all",
        help="Specific archive name (e.g. 'data.1', 'data', 'patchEnv') or 'all'."
    )
    parser.add_argument(
        "--models",
        action="store_true",
        help="Extract 3D models (.obj)."
    )
    parser.add_argument(
        "--textures",
        action="store_true",
        help="Extract textures and sprites (.png)."
    )
    parser.add_argument(
        "--audio",
        action="store_true",
        help="Extract and convert audio (.wav)."
    )
    parser.add_argument(
        "--configs",
        action="store_true",
        help="Extract text and game configurations (.json, .xml, .txt)."
    )
    parser.add_argument(
        "--raw",
        action="store_true",
        help="Export decompressed raw entries (.assets for SerializedFiles, .dat otherwise)."
    )
    parser.add_argument(
        "--all",
        action="store_true",
        help="Extract all categories (models, textures, audio, configs)."
    )
    parser.add_argument(
        "--threads",
        type=int,
        default=4,
        help="Number of parallel worker threads (default: 4)."
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=0,
        help="Limit number of entries processed per archive (0 = no limit)."
    )

    return parser.parse_args()


def main():
    args = parse_args()

    if not args.game_dir:
        print("Error: no Totopia game directory was specified or auto-detected.")
        print("Use --game-dir PATH or set the TOTOPIA_GAME_DIR environment variable.")
        sys.exit(1)

    # Determine extraction filters
    extract_all = args.all or (not args.models and not args.textures and not args.audio and not args.configs and not args.raw)
    extract_models = extract_all or args.models
    extract_textures = extract_all or args.textures
    extract_audio = extract_all or args.audio
    extract_configs = extract_all or args.configs
    extract_raw = args.raw

    print("==================================================")
    print("           TOTOPIA ASSET EXTRACTOR                ")
    print("==================================================")
    print(f"Game Directory : {args.game_dir}")
    print(f"Output Folder  : {args.out_dir}")
    print(f"Categories     : Models={extract_models}, Textures={extract_textures}, Audio={extract_audio}, Configs={extract_configs}, Raw={extract_raw}")
    print(f"Target Archive : {args.archive}")
    print(f"Threads        : {args.threads}")
    if args.limit > 0:
        print(f"Entry Limit    : {args.limit} entries per archive")
    print("==================================================\n")

    # 1. Initialize Decompressor
    print("[1/4] Initializing native decompression engine...")
    try:
        decompressor = JNTEDecompressor()
        print("  -> Decompression engine loaded successfully.\n")
    except Exception as e:
        print(f"Error initializing decompressor: {e}")
        sys.exit(1)

    # 2. Discover Archives
    print("[2/4] Scanning game archives...")
    try:
        gm = TotopiaGameManager(args.game_dir)
        total_archives = len(gm.archives)
        total_assets = gm.total_entries()
        print(f"  -> Found {total_archives} archives containing {total_assets:,} total indexed entries.\n")
    except Exception as e:
        print(f"Error locating archives in {args.game_dir}: {e}")
        sys.exit(1)

    # 3. Setup Processors
    print("[3/4] Preparing export pipeline...")
    audio_conv = AudioConverter()
    processor = AssetProcessor(args.out_dir, audio_converter=audio_conv)
    os.makedirs(args.out_dir, exist_ok=True)
    print("  -> Ready.\n")

    # 4. Process Archives
    print("[4/4] Starting extraction...")
    t0 = time.time()

    total_stats = {"models": 0, "textures": 0, "audio": 0, "raw": 0}

    target_archives = gm.archives.items()
    if args.archive.lower() != "all":
        clean_target = args.archive.replace(".idx", "").replace(".data", "")
        if clean_target in gm.archives:
            target_archives = [(clean_target, gm.archives[clean_target])]
        else:
            print(f"Error: Archive '{args.archive}' not found in game!")
            print(f"Available archives: {', '.join(gm.archives.keys())}")
            sys.exit(1)

    for arch_name, archive in target_archives:
        print(f"\n--- Processing Archive: {arch_name} ({len(archive.entries):,} entries) ---")
        arch_stats = {"models": 0, "textures": 0, "audio": 0, "raw": 0}

        # Sort entries by file offset for sequential streaming and companion lookup
        sorted_entries = sorted(archive.entries, key=lambda e: e.offset)
        if args.limit > 0:
            sorted_entries = sorted_entries[:args.limit]

        with archive:
            for idx, entry in enumerate(sorted_entries):
                try:
                    decompressed = archive.read_decompressed(entry, decompressor)
                    companion = None

                    # If this is a SerializedFile referencing resources, inspect adjacent entry
                    if processor.is_serialized_file(decompressed):
                        if idx + 1 < len(sorted_entries):
                            next_e = sorted_entries[idx + 1]
                            try:
                                next_decomp = archive.read_decompressed(next_e, decompressor)
                                if not processor.is_serialized_file(next_decomp):
                                    companion = next_decomp
                            except Exception:
                                pass

                    stats = processor.process_entry_with_companion(
                        data=decompressed,
                        entry_hash=entry.hash_hex,
                        companion_ress=companion,
                        extract_models=extract_models,
                        extract_textures=extract_textures,
                        extract_audio=extract_audio,
                        extract_configs=extract_configs,
                        extract_raw=extract_raw
                    )
                    for k, v in stats.items():
                        arch_stats[k] += v
                        total_stats[k] += v
                except Exception:
                    pass

                # Progress display
                if (idx + 1) % 25 == 0 or (idx + 1) == len(sorted_entries):
                    pct = ((idx + 1) / len(sorted_entries)) * 100.0
                    print(
                        f"\r  Progress: {idx + 1}/{len(sorted_entries)} ({pct:5.1f}%) | "
                        f"Models: {arch_stats['models']}, Textures: {arch_stats['textures']}, Audio: {arch_stats['audio']}",
                        end="",
                        flush=True
                    )

        print(f"\n  -> Completed {arch_name}: {arch_stats}")

    elapsed = time.time() - t0
    print("\n==================================================")
    print("              EXTRACTION FINISHED                 ")
    print("==================================================")
    print(f"Time Taken : {elapsed:.2f} seconds")
    print(f"3D Models  : {total_stats['models']} exported to {processor.models_dir}")
    print(f"Textures   : {total_stats['textures']} exported to {processor.textures_dir}")
    print(f"Audio      : {total_stats['audio']} exported to {processor.audio_dir}")
    if extract_raw:
        print(f"Raw Assets : {total_stats['raw']} exported to {processor.raw_dir}")
    print(f"Output Dir : {args.out_dir}")
    print("==================================================")


if __name__ == "__main__":
    main()
