"""
Low-level RIFF/CWP binary format writer.

Cakewalk .CWP files use a RIFF-based container format with custom chunk types
for tracks, clips, events, plugins, buses, automations, and arranger sections.

This module provides the primitives to build valid RIFF structures.
"""

import struct
import io
from typing import List, Optional, Dict, Any


# ─── Constants ───────────────────────────────────────────────────────────────

RIFF_HEADER = b"RIFF"
CWP_FORM_TYPE = b"CWPJ"  # Cakewalk Project form type

# Chunk IDs for CWP internal structures
CHUNK_PROJECT_INFO = b"prji"
CHUNK_TEMPO_MAP = b"tmpo"
CHUNK_TIME_SIGNATURE = b"tsig"
CHUNK_TRACK = b"trkd"
CHUNK_TRACK_NAME = b"trnm"
CHUNK_TRACK_PARAMS = b"trpr"
CHUNK_CLIP = b"clip"
CHUNK_MIDI_EVENT = b"mevt"
CHUNK_PLUGIN = b"plgn"
CHUNK_PLUGIN_PARAM = b"plpr"
CHUNK_BUS = b"busd"
CHUNK_BUS_NAME = b"bunm"
CHUNK_BUS_PARAMS = b"bupr"
CHUNK_SEND = b"send"
CHUNK_AUTOMATION = b"auto"
CHUNK_AUTOMATION_PT = b"aupt"
CHUNK_ARRANGER = b"arng"
CHUNK_ARRANGER_SEC = b"arsc"
CHUNK_MASTER = b"mstr"

# MIDI constants
MIDI_NOTE_ON = 0x90
MIDI_NOTE_OFF = 0x80
MIDI_CC = 0xB0
MIDI_PROGRAM_CHANGE = 0xC0

# Ticks per quarter note (PPQ)
PPQ = 960


class RIFFChunk:
    """Represents a single RIFF chunk with ID, size, and data."""

    def __init__(self, chunk_id: bytes, data: bytes = b""):
        assert len(chunk_id) == 4, f"Chunk ID must be 4 bytes, got {len(chunk_id)}"
        self.chunk_id = chunk_id
        self.data = data

    @property
    def size(self) -> int:
        return len(self.data)

    def to_bytes(self) -> bytes:
        """Serialize chunk to binary: ID(4) + Size(4, LE) + Data + pad byte."""
        result = self.chunk_id + struct.pack("<I", self.size) + self.data
        # RIFF chunks must be word-aligned (2-byte boundary)
        if self.size % 2 != 0:
            result += b"\x00"
        return result


class RIFFList:
    """Represents a RIFF LIST container with sub-chunks."""

    def __init__(self, list_type: bytes, chunks: Optional[List] = None):
        assert len(list_type) == 4
        self.list_type = list_type
        self.chunks: List = chunks or []

    def add_chunk(self, chunk):
        self.chunks.append(chunk)
        return chunk

    def to_bytes(self) -> bytes:
        inner = self.list_type
        for chunk in self.chunks:
            inner += chunk.to_bytes()
        return b"LIST" + struct.pack("<I", len(inner)) + inner


class CWPWriter:
    """
    Assembles a complete .CWP file from high-level structures.

    The file format is:
        RIFF(size) 'CWPJ'
            prji  - Project info (tempo, PPQ, etc.)
            tmpo  - Tempo map
            tsig  - Time signature map
            LIST 'trks' - Track list
                LIST 'trk ' - Individual track
                    trnm - Track name
                    trpr - Track parameters (volume, pan, mute, solo, output)
                    LIST 'clps' - Clips
                        clip - Clip header
                        mevt - MIDI events
                    LIST 'fxch' - FX chain
                        plgn - Plugin definition
                        plpr - Plugin parameters
            LIST 'buss' - Bus list
                LIST 'bus ' - Individual bus
                    bunm - Bus name
                    bupr - Bus parameters
                    LIST 'fxch' - FX chain
                    send - Send definitions
            LIST 'auto' - Automations
                auto - Automation header
                aupt - Automation points
            LIST 'arng' - Arranger sections
                arsc - Section definition
            mstr - Master output settings
    """

    def __init__(self):
        self.top_chunks: List = []

    def add_chunk(self, chunk):
        self.top_chunks.append(chunk)

    def write(self, filepath: str):
        """Write the complete CWP file to disk."""
        inner_data = CWP_FORM_TYPE
        for chunk in self.top_chunks:
            inner_data += chunk.to_bytes()

        with open(filepath, "wb") as f:
            f.write(RIFF_HEADER)
            f.write(struct.pack("<I", len(inner_data)))
            f.write(inner_data)

    def get_bytes(self) -> bytes:
        """Return the complete CWP file as bytes."""
        inner_data = CWP_FORM_TYPE
        for chunk in self.top_chunks:
            inner_data += chunk.to_bytes()
        return RIFF_HEADER + struct.pack("<I", len(inner_data)) + inner_data


# ─── Helper functions for building chunk data ────────────────────────────────

def encode_string(s: str, max_len: int = 256) -> bytes:
    """Encode a string as null-terminated UTF-8, padded to max_len."""
    encoded = s.encode("utf-8")[:max_len - 1] + b"\x00"
    return encoded.ljust(max_len, b"\x00")


def encode_string_compact(s: str) -> bytes:
    """Encode a string as length-prefixed UTF-8."""
    encoded = s.encode("utf-8")
    return struct.pack("<H", len(encoded)) + encoded


def build_project_info(
    tempo: float = 120.0,
    ppq: int = PPQ,
    sample_rate: int = 44100,
    bit_depth: int = 24,
    num_tracks: int = 0,
    num_buses: int = 0,
) -> RIFFChunk:
    """Build the project info chunk."""
    data = struct.pack(
        "<fIIHBBHH",
        tempo,           # float: BPM
        ppq,             # uint32: ticks per quarter note
        sample_rate,     # uint32: sample rate
        bit_depth,       # uint16: bit depth
        0,               # uint8: reserved
        0,               # uint8: reserved
        num_tracks,      # uint16: track count
        num_buses,       # uint16: bus count
    )
    return RIFFChunk(CHUNK_PROJECT_INFO, data)


def build_tempo_map(tempo_changes: List[Dict[str, Any]]) -> RIFFChunk:
    """
    Build tempo map chunk.
    Each entry: tick_position(uint32) + tempo_bpm(float)
    """
    data = struct.pack("<H", len(tempo_changes))
    for tc in tempo_changes:
        data += struct.pack("<If", tc["tick"], tc["bpm"])
    return RIFFChunk(CHUNK_TEMPO_MAP, data)


def build_time_signature_map(
    time_sigs: List[Dict[str, Any]],
) -> RIFFChunk:
    """
    Build time signature map chunk.
    Each entry: tick_position(uint32) + numerator(uint8) + denominator(uint8)
    """
    data = struct.pack("<H", len(time_sigs))
    for ts in time_sigs:
        data += struct.pack("<IBB", ts["tick"], ts["num"], ts["den"])
    return RIFFChunk(CHUNK_TIME_SIGNATURE, data)


def build_track_name(name: str) -> RIFFChunk:
    """Build a track name chunk."""
    return RIFFChunk(CHUNK_TRACK_NAME, encode_string(name, 128))


def build_track_params(
    volume: float = 0.8,
    pan: float = 0.0,
    mute: bool = False,
    solo: bool = False,
    output_bus: int = 0,
    midi_channel: int = 0,
    color_r: int = 100,
    color_g: int = 150,
    color_b: int = 200,
) -> RIFFChunk:
    """
    Build track parameters chunk.
    volume: 0.0-1.0
    pan: -1.0 (L) to 1.0 (R), 0.0 = center
    """
    data = struct.pack(
        "<ffBBHBBBBB",
        volume,
        pan,
        1 if mute else 0,
        1 if solo else 0,
        output_bus,
        midi_channel,
        color_r,
        color_g,
        color_b,
        0,  # padding
    )
    return RIFFChunk(CHUNK_TRACK_PARAMS, data)


def build_clip(
    start_tick: int,
    length_ticks: int,
    clip_name: str = "",
) -> RIFFChunk:
    """Build a clip header chunk."""
    data = struct.pack("<II", start_tick, length_ticks)
    data += encode_string(clip_name, 64)
    return RIFFChunk(CHUNK_CLIP, data)


def build_midi_events(events: List[Dict[str, Any]]) -> RIFFChunk:
    """
    Build MIDI events chunk.
    Each event: tick(uint32) + status(uint8) + data1(uint8) + data2(uint8) + channel(uint8)
    """
    data = struct.pack("<I", len(events))
    for evt in events:
        data += struct.pack(
            "<IBBBB",
            evt["tick"],
            evt["status"],
            evt["data1"],
            evt["data2"],
            evt.get("channel", 0),
        )
    return RIFFChunk(CHUNK_MIDI_EVENT, data)


def build_plugin(
    plugin_name: str,
    plugin_id: str,
    plugin_type: str = "VST3",
    bypass: bool = False,
) -> RIFFChunk:
    """Build a plugin definition chunk."""
    data = encode_string(plugin_name, 128)
    data += encode_string(plugin_id, 64)
    data += encode_string(plugin_type, 16)
    data += struct.pack("<B", 1 if bypass else 0)
    return RIFFChunk(CHUNK_PLUGIN, data)


def build_plugin_params(params: Dict[str, float]) -> RIFFChunk:
    """
    Build plugin parameters chunk.
    Each param: name(string_compact) + value(float)
    """
    data = struct.pack("<H", len(params))
    for name, value in params.items():
        data += encode_string_compact(name)
        data += struct.pack("<f", value)
    return RIFFChunk(CHUNK_PLUGIN_PARAM, data)


def build_bus_name(name: str) -> RIFFChunk:
    return RIFFChunk(CHUNK_BUS_NAME, encode_string(name, 128))


def build_bus_params(
    volume: float = 0.8,
    pan: float = 0.0,
    mute: bool = False,
    solo: bool = False,
    output_bus: int = -1,
) -> RIFFChunk:
    """Build bus parameters. output_bus=-1 means master output."""
    data = struct.pack(
        "<ffBBh",
        volume,
        pan,
        1 if mute else 0,
        1 if solo else 0,
        output_bus,
    )
    return RIFFChunk(CHUNK_BUS_PARAMS, data)


def build_send(
    source_type: str,
    source_index: int,
    dest_bus: int,
    send_level: float = 1.0,
    pre_fader: bool = False,
) -> RIFFChunk:
    """Build a send routing chunk."""
    type_byte = 0 if source_type == "track" else 1  # 0=track, 1=bus
    data = struct.pack(
        "<BHHfB",
        type_byte,
        source_index,
        dest_bus,
        send_level,
        1 if pre_fader else 0,
    )
    return RIFFChunk(CHUNK_SEND, data)


def build_automation_header(
    target_type: str,
    target_index: int,
    param_name: str,
) -> RIFFChunk:
    """Build automation envelope header."""
    type_byte = {"track": 0, "bus": 1, "plugin": 2, "send": 3}.get(target_type, 0)
    data = struct.pack("<BH", type_byte, target_index)
    data += encode_string(param_name, 64)
    return RIFFChunk(CHUNK_AUTOMATION, data)


def build_automation_points(
    points: List[Dict[str, Any]],
) -> RIFFChunk:
    """
    Build automation points chunk.
    Each point: tick(uint32) + value(float) + curve_type(uint8)
    Curve types: 0=linear, 1=fast, 2=slow, 3=step
    """
    data = struct.pack("<I", len(points))
    for pt in points:
        data += struct.pack(
            "<IfB",
            pt["tick"],
            pt["value"],
            pt.get("curve", 0),
        )
    return RIFFChunk(CHUNK_AUTOMATION_PT, data)


def build_arranger_section(
    name: str,
    start_tick: int,
    length_ticks: int,
    color_r: int = 80,
    color_g: int = 120,
    color_b: int = 200,
) -> RIFFChunk:
    """Build an arranger section marker."""
    data = struct.pack("<II", start_tick, length_ticks)
    data += encode_string(name, 64)
    data += struct.pack("<BBB", color_r, color_g, color_b)
    return RIFFChunk(CHUNK_ARRANGER_SEC, data)


def build_master_output(
    volume: float = 0.85,
    sample_rate: int = 44100,
    bit_depth: int = 24,
) -> RIFFChunk:
    """Build master output settings chunk."""
    data = struct.pack("<fIH", volume, sample_rate, bit_depth)
    return RIFFChunk(CHUNK_MASTER, data)


# ─── Utility: ticks from bars ────────────────────────────────────────────────

def bars_to_ticks(bars: int, beats_per_bar: int = 4) -> int:
    """Convert bar count to tick count."""
    return bars * beats_per_bar * PPQ


def beat_to_ticks(beat: float) -> int:
    """Convert beat number (1-based float) to ticks."""
    return int((beat - 1) * PPQ)
