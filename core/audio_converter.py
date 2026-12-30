"""
Totopia Extractor - Audio Converter
Extracts Wwise SoundBanks (.bnk) and converts .wem / ADPCM / Vorbis audio to standard .wav using vgmstream.
Prioritizes the self-contained local bin/audio/ directory.
"""

import os
import shutil
import subprocess
import tempfile
from typing import List, Optional


class AudioConverter:
    """
    Automates extraction of Wwise audio banks (.bnk) and streams (.wem)
    into standard playable WAV / OGG files.
    """
    def __init__(
        self,
        bnkextr_path: Optional[str] = None,
        vgmstream_path: Optional[str] = None,
        ffmpeg_path: Optional[str] = None
    ):
        base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        local_bnkextr = os.path.join(base_dir, "bin", "audio", "bnkextr.exe")
        local_vgmstream = os.path.join(base_dir, "bin", "audio", "vgmstream-cli.exe")
        local_ffmpeg = os.path.join(base_dir, "bin", "audio", "ffmpeg.exe")

        def resolve_tool(explicit: Optional[str], local_path: str, tool_name: str) -> str:
            if explicit:
                return explicit
            if os.path.exists(local_path):
                return local_path
            return shutil.which(tool_name) or ""

        self.bnkextr_path = resolve_tool(bnkextr_path, local_bnkextr, "bnkextr")
        self.vgmstream_path = resolve_tool(vgmstream_path, local_vgmstream, "vgmstream-cli")
        self.ffmpeg_path = resolve_tool(ffmpeg_path, local_ffmpeg, "ffmpeg")

    def is_soundbank(self, data: bytes) -> bool:
        return data.startswith(b'BKHD') or data.startswith(b'AKPK')

    def is_wem_stream(self, data: bytes) -> bool:
        return data.startswith(b'RIFF') and (b'WAVE' in data[:16] or b'WEM ' in data[:16])

    def is_audio(self, data: bytes) -> bool:
        return self.is_soundbank(data) or self.is_wem_stream(data)

    def process_audio(
        self,
        data: bytes,
        name: str,
        out_audio_dir: str,
        target_format: str = "wav"
    ) -> List[str]:
        """
        Processes an audio blob (either SoundBank or single WEM stream)
        and converts it into output audio files.
        """
        os.makedirs(out_audio_dir, exist_ok=True)
        created_files = []

        if self.is_soundbank(data):
            # Extract SoundBank (.bnk)
            with tempfile.TemporaryDirectory() as tmp_dir:
                bnk_path = os.path.join(tmp_dir, f"{name}.bnk")
                with open(bnk_path, "wb") as f:
                    f.write(data)

                if os.path.exists(self.bnkextr_path):
                    try:
                        subprocess.run(
                            [self.bnkextr_path, bnk_path],
                            cwd=tmp_dir,
                            stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE,
                            timeout=30
                        )
                    except Exception as e:
                        print(f"Warning: bnkextr error on {name}: {e}")

                # Find extracted wem/wav files
                extracted_wems = [
                    os.path.join(tmp_dir, f)
                    for f in os.listdir(tmp_dir)
                    if f != f"{name}.bnk" and (f.endswith(".wav") or f.endswith(".wem"))
                ]

                for idx, wem_file in enumerate(extracted_wems):
                    out_name = f"{name}_{idx + 1:03d}.{target_format}"
                    out_path = os.path.join(out_audio_dir, out_name)

                    converted = False
                    if os.path.exists(self.vgmstream_path):
                        res = subprocess.run(
                            [self.vgmstream_path, "-o", out_path, wem_file],
                            stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE
                        )
                        if res.returncode == 0 and os.path.exists(out_path):
                            converted = True
                            created_files.append(out_path)

                    if not converted:
                        # Fallback: copy raw extracted wem
                        raw_out = os.path.join(out_audio_dir, f"{name}_{idx + 1:03d}.wem")
                        shutil.copy2(wem_file, raw_out)
                        created_files.append(raw_out)

        elif self.is_wem_stream(data):
            # Single stream
            with tempfile.NamedTemporaryFile(suffix=".wem", delete=False) as tmp:
                tmp.write(data)
                tmp_path = tmp.name

            try:
                out_path = os.path.join(out_audio_dir, f"{name}.{target_format}")
                converted = False
                if os.path.exists(self.vgmstream_path):
                    res = subprocess.run(
                        [self.vgmstream_path, "-o", out_path, tmp_path],
                        stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE
                    )
                    if res.returncode == 0 and os.path.exists(out_path):
                        converted = True
                        created_files.append(out_path)

                if not converted:
                    raw_out = os.path.join(out_audio_dir, f"{name}.wem")
                    shutil.copy2(tmp_path, raw_out)
                    created_files.append(raw_out)
            finally:
                if os.path.exists(tmp_path):
                    os.remove(tmp_path)

        return created_files
