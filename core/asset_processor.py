"""
Totopia Extractor - Asset Processor
Processes decompressed Unity SerializedFiles and extracts 3D Models, Textures, and Audio.
Automatically links companion .resS vertex/texture streams by offset adjacency.
"""

import io
import os
import re
from typing import Dict, List, Optional
import UnityPy
from UnityPy.streams import EndianBinaryReader
from core.audio_converter import AudioConverter


class AssetProcessor:
    """
    Parses Unity SerializedFiles and exports Models, Textures, and Audio.
    """
    def __init__(self, output_dir: str, audio_converter: Optional[AudioConverter] = None):
        self.output_dir = output_dir
        self.audio_converter = audio_converter or AudioConverter()

        self.models_dir = os.path.join(output_dir, "models")
        self.textures_dir = os.path.join(output_dir, "textures")
        self.audio_dir = os.path.join(output_dir, "audio")
        self.configs_dir = os.path.join(output_dir, "configs")
        self.raw_dir = os.path.join(output_dir, "raw")

    def is_serialized_file(self, data: bytes) -> bool:
        if len(data) < 40:
            return False
        return b'2022.3.' in data[:80] or (data[:4] == b'\x00\x00\x00\x00' and len(data) > 100)

    def extract_res_names(self, data: bytes) -> List[str]:
        """
        Finds any embedded .resS path references in the serialized metadata.
        """
        matches = re.findall(rb'[a-zA-Z0-9_\-\./]+\.resS', data)
        results = []
        for m in matches:
            decoded = m.decode('latin1', errors='ignore')
            results.append(decoded)
            results.append(os.path.basename(decoded))
        return list(set(results))

    def process_entry_with_companion(
        self,
        data: bytes,
        entry_hash: str,
        companion_ress: Optional[bytes] = None,
        extract_models: bool = True,
        extract_textures: bool = True,
        extract_audio: bool = True,
        extract_configs: bool = True,
        extract_raw: bool = False
    ) -> Dict[str, int]:
        """
        Processes a decompressed entry with its optional adjacent .resS stream.
        """
        stats = {"models": 0, "textures": 0, "audio": 0, "configs": 0, "raw": 0}

        # 1. Raw mode
        if extract_raw:
            os.makedirs(self.raw_dir, exist_ok=True)
            ext = ".assets" if self.is_serialized_file(data) else ".dat"
            raw_path = os.path.join(self.raw_dir, f"{entry_hash}{ext}")
            with open(raw_path, "wb") as f:
                f.write(data)
            stats["raw"] += 1

        # 2. Audio (Wwise SoundBank / WEM)
        if extract_audio and self.audio_converter.is_audio(data):
            created = self.audio_converter.process_audio(data, entry_hash, self.audio_dir)
            stats["audio"] += len(created)
            return stats

        # 3. Unity SerializedFile
        if self.is_serialized_file(data):
            try:
                env = UnityPy.Environment()

                # Register companion .resS stream under all referenced path names
                if companion_ress:
                    ress_names = self.extract_res_names(data)
                    reader = EndianBinaryReader(io.BytesIO(companion_ress))
                    if ress_names:
                        for rname in ress_names:
                            env.register_cab(rname, reader)
                    else:
                        env.register_cab("companion.resS", reader)

                env.load_file(data, name=f"{entry_hash}.assets")

                for obj in env.objects:
                    # 3D Models (Mesh)
                    if extract_models and obj.type.name == "Mesh":
                        try:
                            m = obj.read()
                            mesh_name = m.m_Name if hasattr(m, "m_Name") and m.m_Name else f"Mesh_{entry_hash}_{obj.path_id}"
                            mesh_name = "".join(c for c in mesh_name if c.isalnum() or c in "._- ")

                            obj_data = m.export()
                            if obj_data:
                                os.makedirs(self.models_dir, exist_ok=True)
                                out_obj_path = os.path.join(self.models_dir, f"{mesh_name}.obj")
                                with open(out_obj_path, "w", encoding="utf-8") as f:
                                    f.write(obj_data)
                                stats["models"] += 1
                        except Exception:
                            pass

                    # Textures (Texture2D / Sprite)
                    elif extract_textures and obj.type.name in ["Texture2D", "Sprite"]:
                        try:
                            t = obj.read()
                            tex_name = t.m_Name if hasattr(t, "m_Name") and t.m_Name else f"Tex_{entry_hash}_{obj.path_id}"
                            tex_name = "".join(c for c in tex_name if c.isalnum() or c in "._- ")

                            if hasattr(t, "image") and t.image:
                                os.makedirs(self.textures_dir, exist_ok=True)
                                out_tex_path = os.path.join(self.textures_dir, f"{tex_name}.png")
                                t.image.save(out_tex_path, format="PNG")
                                stats["textures"] += 1
                        except Exception:
                            pass

                    # Text & Game Configurations (TextAsset)
                    elif extract_configs and obj.type.name == "TextAsset":
                        try:
                            txt = obj.read()
                            txt_name = txt.m_Name if hasattr(txt, "m_Name") and txt.m_Name else f"Config_{entry_hash}_{obj.path_id}"
                            txt_name = "".join(c for c in txt_name if c.isalnum() or c in "._- ")

                            raw_bytes = getattr(txt, "m_Script", getattr(txt, "script", b""))
                            if isinstance(raw_bytes, str):
                                raw_bytes = raw_bytes.encode("utf-8")

                            if raw_bytes:
                                os.makedirs(self.configs_dir, exist_ok=True)
                                # Detect extension (.json, .xml, .lua, .bytes or .txt)
                                ext = ".txt"
                                if raw_bytes.strip().startswith(b"{") or raw_bytes.strip().startswith(b"["):
                                    ext = ".json"
                                elif raw_bytes.strip().startswith(b"<?xml") or raw_bytes.strip().startswith(b"<"):
                                    ext = ".xml"

                                out_txt_path = os.path.join(self.configs_dir, f"{txt_name}{ext}")
                                with open(out_txt_path, "wb") as f:
                                    f.write(raw_bytes)
                                stats["configs"] += 1
                        except Exception:
                            pass

            except Exception:
                pass

        return stats
