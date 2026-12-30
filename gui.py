"""
Totopia Extractor - Graphical User Interface (GUI)
Modern Tkinter interface for extracting 3D Models, Textures, and Audio from Totopia.
"""

import os
import subprocess
import sys
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from core.archive_parser import TotopiaGameManager
from core.asset_processor import AssetProcessor
from core.audio_converter import AudioConverter
from core.decompressor import JNTEDecompressor
from core.paths import default_output_dir, detect_game_dir


class TotopiaExtractorGUI(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Totopia Asset Extractor")
        self.geometry("780x640")
        self.minsize(700, 550)

        # Style configuration
        self._setup_styles()

        # State
        self.is_running = False
        self.stop_requested = False
        self.game_manager = None
        self.decompressor = None

        # Variables
        self.game_dir_var = tk.StringVar(value=detect_game_dir())
        self.out_dir_var = tk.StringVar(value=default_output_dir())
        self.archive_var = tk.StringVar(value="All Archives")
        self.limit_var = tk.StringVar(value="0")

        self.models_var = tk.BooleanVar(value=True)
        self.textures_var = tk.BooleanVar(value=True)
        self.audio_var = tk.BooleanVar(value=True)
        self.raw_var = tk.BooleanVar(value=False)

        self.status_var = tk.StringVar(value="Ready to start.")
        self.stat_models_var = tk.StringVar(value="0")
        self.stat_textures_var = tk.StringVar(value="0")
        self.stat_audio_var = tk.StringVar(value="0")
        self.stat_raw_var = tk.StringVar(value="0")

        # Build UI
        self._build_ui()
        self._scan_game_archives_async()

    def _setup_styles(self):
        self.style = ttk.Style(self)
        self.style.theme_use("clam")

        # Color palette
        bg_color = "#1e1e2e"
        panel_color = "#252538"
        accent_color = "#7aa2f7"
        text_color = "#c0caf5"

        self.configure(bg=bg_color)
        self.style.configure(".", background=bg_color, foreground=text_color, font=("Segoe UI", 9))
        self.style.configure("TLabel", background=bg_color, foreground=text_color)
        self.style.configure("Header.TLabel", font=("Segoe UI", 12, "bold"), foreground=accent_color)
        self.style.configure("TLabelframe", background=panel_color, foreground=accent_color)
        self.style.configure("TLabelframe.Label", background=panel_color, foreground=accent_color, font=("Segoe UI", 10, "bold"))
        self.style.configure("TCheckbutton", background=panel_color, foreground=text_color)
        self.style.configure("TButton", font=("Segoe UI", 9, "bold"), padding=5)

    def _build_ui(self):
        # 1. Header
        header_frame = ttk.Frame(self)
        header_frame.pack(fill="x", padx=15, pady=(10, 5))
        ttk.Label(header_frame, text="Totopia Asset Extractor", style="Header.TLabel").pack(side="left")
        ttk.Label(header_frame, text="3D Model, Texture & Audio Extractor (Unity JNFS/JNTE)", font=("Segoe UI", 9, "italic")).pack(side="left", padx=10)

        # 2. Paths Configuration Frame
        paths_frame = ttk.LabelFrame(self, text="Game & Output Directories", padding=10)
        paths_frame.pack(fill="x", padx=15, pady=5)

        # Game Dir
        ttk.Label(paths_frame, text="Game Folder:").grid(row=0, column=0, sticky="w", pady=2)
        ttk.Entry(paths_frame, textvariable=self.game_dir_var, width=65).grid(row=0, column=1, padx=5, pady=2, sticky="ew")
        ttk.Button(paths_frame, text="Browse...", command=self._browse_game_dir).grid(row=0, column=2, padx=2, pady=2)

        # Output Dir
        ttk.Label(paths_frame, text="Output Folder:").grid(row=1, column=0, sticky="w", pady=2)
        ttk.Entry(paths_frame, textvariable=self.out_dir_var, width=65).grid(row=1, column=1, padx=5, pady=2, sticky="ew")
        ttk.Button(paths_frame, text="Browse...", command=self._browse_out_dir).grid(row=1, column=2, padx=2, pady=2)
        paths_frame.columnconfigure(1, weight=1)

        # 3. Settings Frame
        settings_frame = ttk.LabelFrame(self, text="Extraction Options", padding=10)
        settings_frame.pack(fill="x", padx=15, pady=5)

        # Checkboxes
        check_box_frame = ttk.Frame(settings_frame)
        check_box_frame.pack(fill="x", pady=2)
        ttk.Checkbutton(check_box_frame, text="3D Models (.obj)", variable=self.models_var).pack(side="left", padx=10)
        ttk.Checkbutton(check_box_frame, text="Textures (.png)", variable=self.textures_var).pack(side="left", padx=10)
        ttk.Checkbutton(check_box_frame, text="Wwise Audio (.wav)", variable=self.audio_var).pack(side="left", padx=10)
        ttk.Checkbutton(check_box_frame, text="Raw Unity (.assets / .dat)", variable=self.raw_var).pack(side="left", padx=10)

        # Filter row (Archive + Limit)
        filter_row = ttk.Frame(settings_frame)
        filter_row.pack(fill="x", pady=(8, 2))
        ttk.Label(filter_row, text="Target Archive:").pack(side="left", padx=(5, 5))
        self.archive_cb = ttk.Combobox(filter_row, textvariable=self.archive_var, state="readonly", width=25)
        self.archive_cb.pack(side="left", padx=5)

        ttk.Label(filter_row, text="Limit per Archive (0 = no limit):").pack(side="left", padx=(20, 5))
        ttk.Entry(filter_row, textvariable=self.limit_var, width=8).pack(side="left", padx=5)

        # 4. Statistics Dashboard
        stats_frame = ttk.LabelFrame(self, text="Extraction Statistics", padding=8)
        stats_frame.pack(fill="x", padx=15, pady=5)

        s_box = ttk.Frame(stats_frame)
        s_box.pack(fill="x")
        ttk.Label(s_box, text="Models:").pack(side="left", padx=(10, 2))
        ttk.Label(s_box, textvariable=self.stat_models_var, font=("Segoe UI", 9, "bold")).pack(side="left", padx=(0, 20))

        ttk.Label(s_box, text="Textures:").pack(side="left", padx=(10, 2))
        ttk.Label(s_box, textvariable=self.stat_textures_var, font=("Segoe UI", 9, "bold")).pack(side="left", padx=(0, 20))

        ttk.Label(s_box, text="Audio:").pack(side="left", padx=(10, 2))
        ttk.Label(s_box, textvariable=self.stat_audio_var, font=("Segoe UI", 9, "bold")).pack(side="left", padx=(0, 20))

        ttk.Label(s_box, text="Raw:").pack(side="left", padx=(10, 2))
        ttk.Label(s_box, textvariable=self.stat_raw_var, font=("Segoe UI", 9, "bold")).pack(side="left")

        # 5. Progress and Log Box
        log_frame = ttk.LabelFrame(self, text="Progress & Live Log", padding=8)
        log_frame.pack(fill="both", expand=True, padx=15, pady=5)

        self.progress_bar = ttk.Progressbar(log_frame, orient="horizontal", mode="determinate")
        self.progress_bar.pack(fill="x", pady=(2, 5))

        self.status_label = ttk.Label(log_frame, textvariable=self.status_var)
        self.status_label.pack(anchor="w", pady=(0, 5))

        self.log_text = tk.Text(log_frame, height=10, bg="#181825", fg="#a6adc8", font=("Consolas", 8), relief="flat")
        self.log_text.pack(fill="both", expand=True)

        # 6. Action Buttons Bar
        btn_bar = ttk.Frame(self)
        btn_bar.pack(fill="x", padx=15, pady=(5, 12))

        self.start_btn = tk.Button(
            btn_bar, text="Start Extraction", bg="#89b4fa", fg="#11111b",
            font=("Segoe UI", 10, "bold"), relief="flat", padx=15, pady=6,
            command=self._start_extraction
        )
        self.start_btn.pack(side="left", padx=5)

        self.stop_btn = tk.Button(
            btn_bar, text="Stop", bg="#f38ba8", fg="#11111b",
            font=("Segoe UI", 9, "bold"), relief="flat", padx=12, pady=6,
            state="disabled", command=self._stop_extraction
        )
        self.stop_btn.pack(side="left", padx=5)

        self.open_out_btn = tk.Button(
            btn_bar, text="Open Output Folder", bg="#313244", fg="#cdd6f4",
            font=("Segoe UI", 9), relief="flat", padx=12, pady=6,
            command=self._open_output_dir
        )
        self.open_out_btn.pack(side="right", padx=5)

    def _browse_game_dir(self):
        initial = self.game_dir_var.get()
        chosen = filedialog.askdirectory(
            initialdir=initial if os.path.isdir(initial) else None,
            title="Select the Totopia Game Folder",
        )
        if chosen:
            self.game_dir_var.set(chosen)
            self._scan_game_archives_async()

    def _browse_out_dir(self):
        initial = self.out_dir_var.get()
        chosen = filedialog.askdirectory(
            initialdir=initial if os.path.isdir(initial) else None,
            title="Select the Output Folder",
        )
        if chosen:
            self.out_dir_var.set(chosen)

    def _open_output_dir(self):
        out_dir = self.out_dir_var.get()
        os.makedirs(out_dir, exist_ok=True)
        subprocess.Popen(f'explorer "{os.path.abspath(out_dir)}"')

    def _log(self, text: str):
        self.log_text.insert("end", text + "\n")
        self.log_text.see("end")

    def _scan_game_archives_async(self):
        def worker():
            g_dir = self.game_dir_var.get().strip()
            if not g_dir:
                self.status_var.set("Select the Totopia game folder to begin.")
                self._log("No game folder selected. Use Browse... to locate your Totopia installation.")
                return
            try:
                self.game_manager = TotopiaGameManager(g_dir)
                archive_names = ["All Archives"] + list(self.game_manager.archives.keys())
                self.archive_cb["values"] = archive_names
                self.archive_var.set("All Archives")
                total = self.game_manager.total_entries()
                self.status_var.set(f"Found {len(self.game_manager.archives)} archives with {total:,} indexed assets.")
                self._log(f"-> Found {len(self.game_manager.archives)} archives in {g_dir}")
            except Exception as e:
                self.status_var.set(f"Warning: StreamingAssets not found in {g_dir}")
                self._log(f"Error reading StreamingAssets: {e}")

        threading.Thread(target=worker, daemon=True).start()

    def _start_extraction(self):
        if self.is_running:
            return

        game_dir = self.game_dir_var.get()
        out_dir = self.out_dir_var.get()

        if not os.path.exists(game_dir):
            messagebox.showerror("Error", f"Game folder not found:\n{game_dir}")
            return

        try:
            limit = int(self.limit_var.get().strip() or "0")
        except ValueError:
            limit = 0

        self.is_running = True
        self.stop_requested = False
        self.start_btn.config(state="disabled")
        self.stop_btn.config(state="normal")
        self.progress_bar["value"] = 0

        threading.Thread(target=self._run_extraction_thread, args=(game_dir, out_dir, limit), daemon=True).start()

    def _stop_extraction(self):
        if self.is_running:
            self.stop_requested = True
            self.status_var.set("Stop requested by user...")
            self._log("-> Stopping after the current item...")

    def _run_extraction_thread(self, game_dir: str, out_dir: str, limit: int):
        try:
            self._log("\n--- STARTING EXTRACTION ---")
            self.status_var.set("Initializing ZSTD decompression engine...")

            if not self.decompressor:
                self.decompressor = JNTEDecompressor()

            if not self.game_manager:
                self.game_manager = TotopiaGameManager(game_dir)

            audio_conv = AudioConverter()
            processor = AssetProcessor(out_dir, audio_converter=audio_conv)

            target_archive_str = self.archive_var.get()
            if "All" in target_archive_str:
                target_archives = list(self.game_manager.archives.items())
            else:
                arch = self.game_manager.get_archive(target_archive_str)
                target_archives = [(target_archive_str, arch)] if arch else []

            total_entries_count = sum(
                min(len(a.entries), limit) if limit > 0 else len(a.entries)
                for _, a in target_archives
            )

            processed_total = 0
            stats_acc = {"models": 0, "textures": 0, "audio": 0, "raw": 0}

            t0 = time.time()

            for arch_name, archive in target_archives:
                if self.stop_requested:
                    break

                self._log(f"\nExtracting archive: {arch_name} ({len(archive.entries):,} entries)...")
                sorted_entries = sorted(archive.entries, key=lambda e: e.offset)
                if limit > 0:
                    sorted_entries = sorted_entries[:limit]

                with archive:
                    for idx, entry in enumerate(sorted_entries):
                        if self.stop_requested:
                            break

                        try:
                            decomp = archive.read_decompressed(entry, self.decompressor)
                            companion = None

                            if processor.is_serialized_file(decomp):
                                if idx + 1 < len(sorted_entries):
                                    next_e = sorted_entries[idx + 1]
                                    try:
                                        next_d = archive.read_decompressed(next_e, self.decompressor)
                                        if not processor.is_serialized_file(next_d):
                                            companion = next_d
                                    except Exception:
                                        pass

                            st = processor.process_entry_with_companion(
                                data=decomp,
                                entry_hash=entry.hash_hex,
                                companion_ress=companion,
                                extract_models=self.models_var.get(),
                                extract_textures=self.textures_var.get(),
                                extract_audio=self.audio_var.get(),
                                extract_raw=self.raw_var.get()
                            )
                            for k, v in st.items():
                                stats_acc[k] += v

                        except Exception:
                            pass

                        processed_total += 1

                        # Update UI periodically
                        if processed_total % 10 == 0 or processed_total == total_entries_count:
                            pct = (processed_total / max(1, total_entries_count)) * 100.0
                            self.progress_bar["value"] = pct
                            self.status_var.set(f"Processing: {processed_total}/{total_entries_count} ({pct:.1f}%)")
                            self.stat_models_var.set(str(stats_acc["models"]))
                            self.stat_textures_var.set(str(stats_acc["textures"]))
                            self.stat_audio_var.set(str(stats_acc["audio"]))
                            self.stat_raw_var.set(str(stats_acc["raw"]))

                self._log(f"-> Archive {arch_name} completed.")

            elapsed = time.time() - t0
            self.progress_bar["value"] = 100.0

            if self.stop_requested:
                self.status_var.set(f"Stopped. Processed {processed_total} assets in {elapsed:.1f}s.")
                self._log("\nExtraction stopped by user.")
            else:
                self.status_var.set(f"Completed successfully in {elapsed:.1f}s!")
                self._log(f"\nEXTRACTION COMPLETE! Models: {stats_acc['models']}, Textures: {stats_acc['textures']}, Audio: {stats_acc['audio']}.")
                messagebox.showinfo("Success", f"Extraction complete!\n\nModels: {stats_acc['models']}\nTextures: {stats_acc['textures']}\nAudio: {stats_acc['audio']}\nTime: {elapsed:.1f} seconds")

        except Exception as e:
            self._log(f"Fatal error during extraction: {e}")
            messagebox.showerror("Error", f"An error occurred:\n{e}")
        finally:
            self.is_running = False
            self.start_btn.config(state="normal")
            self.stop_btn.config(state="disabled")


def main():
    app = TotopiaExtractorGUI()
    app.mainloop()


if __name__ == "__main__":
    main()
