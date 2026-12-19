#!/usr/bin/env python3
"""Shared utilities for drama-recap-cinema (cross-platform, zero hardcoded paths)."""
from __future__ import annotations

import copy
import json
import math
import re
import shutil
import subprocess
import wave
from pathlib import Path
from typing import Any, Optional

import numpy as np

SKILL_DIR = Path(__file__).resolve().parent.parent
PRESETS_DIR = SKILL_DIR / "presets"
EXAMPLES_DIR = SKILL_DIR / "examples"


def find_ffmpeg() -> str:
    """Locate ffmpeg executable; fallback to imageio-ffmpeg bundled binary."""
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    try:
        import imageio_ffmpeg  # type: ignore

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception as exc:
        raise RuntimeError(
            "ffmpeg not found in PATH and imageio-ffmpeg is unavailable. "
            "Install ffmpeg or run: pip install imageio-ffmpeg"
        ) from exc


def find_ffprobe() -> Optional[str]:
    """Locate ffprobe executable if available (fallback parser uses ffmpeg -i)."""
    return shutil.which("ffprobe")


def probe_media_info(path: Path) -> dict[str, Any]:
    """Probe basic video/audio metadata via ffprobe, falling back to ffmpeg stderr."""
    ffprobe = find_ffprobe()
    if ffprobe:
        res = subprocess.run(
            [ffprobe, "-v", "error", "-show_format", "-show_streams", "-of", "json", str(path)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="ignore",
            check=True,
        )
        data = json.loads(res.stdout)
        fmt = data.get("format", {})
        info: dict[str, Any] = {
            "duration": float(fmt.get("duration", 0.0) or 0.0),
            "size_bytes": int(fmt.get("size", path.stat().st_size if path.exists() else 0) or 0),
            "bit_rate": int(fmt.get("bit_rate", 0) or 0),
            "width": 0,
            "height": 0,
            "fps": 0.0,
            "pix_fmt": "",
            "video_codec": "",
            "audio_codec": "",
            "sample_rate": 0,
            "channels": 0,
            "rotation": 0,
        }
        for s in data.get("streams", []):
            if s.get("codec_type") == "video" and info["width"] == 0:
                info["width"] = int(s.get("width", 0) or 0)
                info["height"] = int(s.get("height", 0) or 0)
                info["pix_fmt"] = s.get("pix_fmt", "")
                info["video_codec"] = s.get("codec_name", "")
                rfr = s.get("r_frame_rate", "0/1")
                if "/" in rfr:
                    num, den = rfr.split("/", 1)
                    info["fps"] = round(float(num) / max(1.0, float(den)), 3)
                else:
                    info["fps"] = float(rfr or 0.0)
                for sd in s.get("side_data_list", []) or []:
                    if "rotation" in sd:
                        info["rotation"] = int(sd["rotation"])
                tags = s.get("tags", {}) or {}
                if "rotate" in tags:
                    try:
                        info["rotation"] = int(tags["rotate"])
                    except ValueError:
                        pass
            elif s.get("codec_type") == "audio" and info["sample_rate"] == 0:
                info["audio_codec"] = s.get("codec_name", "")
                info["sample_rate"] = int(s.get("sample_rate", 0) or 0)
                info["channels"] = int(s.get("channels", 0) or 0)
        return info

    # Fallback: parse ffmpeg -i stderr
    ffmpeg = find_ffmpeg()
    res = subprocess.run(
        [ffmpeg, "-hide_banner", "-i", str(path)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="ignore",
    )
    err = res.stderr
    info = {
        "duration": 0.0,
        "size_bytes": path.stat().st_size if path.exists() else 0,
        "bit_rate": 0,
        "width": 0,
        "height": 0,
        "fps": 0.0,
        "pix_fmt": "",
        "video_codec": "",
        "audio_codec": "",
        "sample_rate": 0,
        "channels": 0,
        "rotation": 0,
    }
    m_dur = re.search(r"Duration:\s*(\d+):(\d+):([\d.]+)", err)
    if m_dur:
        info["duration"] = int(m_dur.group(1)) * 3600 + int(m_dur.group(2)) * 60 + float(m_dur.group(3))
    m_vid = re.search(r"Video:\s*([a-zA-Z0-9_]+).*?(\d{2,5})x(\d{2,5})", err)
    if m_vid:
        info["video_codec"] = m_vid.group(1)
        info["width"] = int(m_vid.group(2))
        info["height"] = int(m_vid.group(3))
    m_fps = re.search(r"([\d.]+)\s*fps", err)
    if m_fps:
        info["fps"] = float(m_fps.group(1))
    m_aud = re.search(r"Audio:\s*([a-zA-Z0-9_]+).*?(\d+)\s*Hz,\s*(mono|stereo|\d+\s*channels)", err)
    if m_aud:
        info["audio_codec"] = m_aud.group(1)
        info["sample_rate"] = int(m_aud.group(2))
        info["channels"] = 1 if m_aud.group(3) == "mono" else 2
    return info


def measure_ebur128(path: Path) -> dict[str, Optional[float]]:
    """Measure Integrated LUFS, LRA, and True Peak dBFS using ffmpeg ebur128."""
    ffmpeg = find_ffmpeg()
    res = subprocess.run(
        [ffmpeg, "-hide_banner", "-i", str(path), "-af", "ebur128=peak=true:framelog=quiet", "-f", "null", "-"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="ignore",
        check=True,
    )
    txt = res.stderr
    summary_idx = txt.rfind("Summary:")
    tail = txt[summary_idx:] if summary_idx >= 0 else txt
    m_i = re.search(r"I:\s*([-\d.]+)\s*LUFS", tail)
    m_lra = re.search(r"LRA:\s*([-\d.]+)\s*LU", tail)
    m_tp = re.search(r"True peak:[\s\S]*?Peak:\s*([-\d.]+)\s*dBFS", tail)
    if not m_tp:
        m_tp = re.search(r"Peak:\s*([-\d.]+)\s*dBFS", tail)
    return {
        "integrated_lufs": float(m_i.group(1)) if m_i else None,
        "lra_lu": float(m_lra.group(1)) if m_lra else None,
        "true_peak_dbfs": float(m_tp.group(1)) if m_tp else None,
    }


def deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    """Recursively merge override dictionary into base dictionary (non-mutating)."""
    out = copy.deepcopy(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def list_builtin_presets() -> list[str]:
    return sorted(p.stem for p in PRESETS_DIR.glob("*.json"))


def load_preset(preset_ref: str = "cinema_mystery_235", overrides: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    """Load preset by built-in name or JSON file path and merge optional overrides."""
    candidate = Path(preset_ref)
    if not candidate.exists():
        stem = preset_ref[:-5] if preset_ref.endswith(".json") else preset_ref
        candidate = PRESETS_DIR / f"{stem}.json"
    if not candidate.exists():
        available = ", ".join(list_builtin_presets())
        raise FileNotFoundError(f"Preset not found: {preset_ref!r}. Built-in presets: {available}")
    base = json.loads(candidate.read_text(encoding="utf-8"))
    return deep_merge(base, overrides or {})


def resolve_project_root(manifest_path: Path) -> Path:
    """If manifest sits inside <proj>/02_script/, treat <proj> as root; else manifest parent."""
    parent = manifest_path.resolve().parent
    if parent.name == "02_script":
        return parent.parent
    return parent


def resolve_path(project_root: Path, value: str) -> Path:
    p = Path(value)
    return p if p.is_absolute() else (project_root / p).resolve()


def build_video_filter(video_cfg: dict[str, Any], fade_in_s: float = 0.0, fade_out_s: float = 0.0, frames: Optional[int] = None) -> str:
    """Construct FFmpeg video filter chain purely from preset configuration."""
    w = int(video_cfg.get("width", 1920))
    h = int(video_cfg.get("height", 1080))
    fps = int(video_cfg.get("fps", 30))
    parts: list[str] = []

    if video_cfg.get("flip_180"):
        parts.extend(["hflip", "vflip"])
    elif video_cfg.get("hflip"):
        parts.append("hflip")

    zoom = float(video_cfg.get("crop_scale_zoom", 1.0))
    if zoom > 1.001:
        zw = int(round(w * zoom / 2.0)) * 2
        zh = int(round(h * zoom / 2.0)) * 2
        parts.append(f"scale={zw}:{zh}:flags=lanczos")
        parts.append(f"crop={w}:{h}:(iw-{w})/2:(ih-{h})/2")
    else:
        parts.append(f"scale={w}:{h}:flags=lanczos")

    cas = float(video_cfg.get("cas_strength", 0.0))
    if cas > 0.0:
        parts.append(f"cas={cas:.2f}")

    lb = video_cfg.get("letterbox", {}) or {}
    if lb.get("enabled"):
        top_px = int(lb.get("top_px", 0))
        bot_px = int(lb.get("bottom_px", 0))
        col = lb.get("color", "black")
        if top_px > 0:
            parts.append(f"drawbox=x=0:y=0:w=iw:h={top_px}:color={col}@1:t=fill")
        if bot_px > 0:
            parts.append(f"drawbox=x=0:y=ih-{bot_px}:w=iw:h={bot_px}:color={col}@1:t=fill")

    parts.append(f"fps={fps}")
    parts.append("format=yuv420p")

    if fade_in_s > 0.0:
        parts.append(f"fade=t=in:st=0:d={fade_in_s:.3f}")
    if fade_out_s > 0.0 and frames is not None:
        fade_st = max(0.0, (frames / float(fps)) - fade_out_s)
        parts.append(f"fade=t=out:st={fade_st:.3f}:d={fade_out_s:.3f}")

    return ",".join(parts)


def decode_stereo(path: Path, sr: int = 48000, ss: Optional[float] = None, dur: Optional[float] = None) -> np.ndarray:
    """Decode any audio/video stream into float64 stereo array shape (N, 2)."""
    ffmpeg = find_ffmpeg()
    cmd = [ffmpeg, "-v", "error"]
    if ss is not None:
        cmd += ["-ss", f"{ss:.3f}"]
    if dur is not None:
        cmd += ["-t", f"{dur:.3f}"]
    cmd += ["-i", str(path), "-vn", "-ar", str(sr), "-ac", "2", "-f", "f32le", "-acodec", "pcm_f32le", "pipe:1"]
    res = subprocess.run(cmd, capture_output=True, check=True)
    if not res.stdout:
        raise ValueError(f"Decoded audio stream is empty: {path}")
    arr = np.frombuffer(res.stdout, dtype="<f4").astype(np.float64)
    return arr.reshape(-1, 2)


def write_wav_16(samples: np.ndarray, out_wav: Path, sr: int = 48000) -> Path:
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    clipped = np.clip(samples, -0.999, 0.999)
    pcm16 = np.round(clipped * 32767.0).astype("<i2")
    with wave.open(str(out_wav), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm16.tobytes())
    return out_wav


def place_audio(
    bed: np.ndarray,
    clip: np.ndarray,
    start_sec: float,
    sr: int = 48000,
    gain: float = 1.0,
    fade_in: float = 0.015,
    fade_out: float = 0.02,
) -> None:
    s_idx = int(round(start_sec * sr))
    if s_idx >= len(bed) or s_idx + len(clip) <= 0:
        return
    clip_off = 0
    if s_idx < 0:
        clip_off = -s_idx
        s_idx = 0
    e_idx = min(len(bed), s_idx + (len(clip) - clip_off))
    use_n = e_idx - s_idx
    if use_n <= 0:
        return
    seg = clip[clip_off : clip_off + use_n].copy() * gain
    fi = min(use_n // 2, int(round(fade_in * sr)))
    fo = min(use_n // 2, int(round(fade_out * sr)))
    if fi > 1:
        seg[:fi] *= np.linspace(0.0, 1.0, fi)[:, None]
    if fo > 1:
        seg[-fo:] *= np.linspace(1.0, 0.0, fo)[:, None]
    bed[s_idx:e_idx] += seg


def measure_active_rms(pcm: np.ndarray, thresh: float = 0.008) -> float:
    mag = np.max(np.abs(pcm), axis=1)
    act = pcm[mag > thresh]
    if len(act) < 400:
        return float(math.sqrt(float(np.mean(pcm**2)) + 1e-12))
    return float(math.sqrt(float(np.mean(act**2)) + 1e-12))


def parse_align(align_path: Path) -> tuple[str, list[float], list[float]]:
    data = json.loads(align_path.read_text(encoding="utf-8"))
    chars = data["characters"]
    starts = data["character_start_times_seconds"]
    ends = data["character_end_times_seconds"]
    return "".join(chars), starts, ends


def find_span(full: str, starts: list[float], ends: list[float], needle: str, pos: int = 0) -> tuple[float, float, int]:
    idx = full.find(needle, pos)
    if idx < 0:
        raise ValueError(f"Clause needle not found from index {pos}: {needle!r}")
    end_idx = idx + len(needle) - 1
    return float(starts[idx]), float(ends[end_idx]), end_idx + 1


def fmt_ass(sec: float) -> str:
    cs = int(round(max(0.0, sec) * 100))
    h, rem = divmod(cs, 360000)
    m, rem = divmod(rem, 6000)
    s, c = divmod(rem, 100)
    return f"{h}:{m:02d}:{s:02d}.{c:02d}"


def fmt_srt(sec: float) -> str:
    ms = int(round(max(0.0, sec) * 1000))
    h, rem = divmod(ms, 3600000)
    m, rem = divmod(rem, 60000)
    s, mil = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{mil:03d}"


def fmt_chap(sec: float) -> str:
    total = int(round(max(0.0, sec)))
    m, s = divmod(total, 60)
    return f"{m:02d}:{s:02d}"


def normalize_cues_no_overlap(
    cues: list[dict[str, Any]],
    merge_gap_s: float = 0.35,
    min_dur_s: float = 0.35,
) -> list[dict[str, Any]]:
    """Sort subtitle cues and guarantee zero overlaps and sensible minimum duration."""
    ordered = sorted(copy.deepcopy(cues), key=lambda x: (float(x["start"]), float(x["end"])))
    for i in range(len(ordered) - 1):
        cur = ordered[i]
        nxt = ordered[i + 1]
        if cur["end"] > nxt["start"]:
            cur["end"] = nxt["start"]
        elif cur.get("style") == nxt.get("style") == "Narrator" and 0.0 < nxt["start"] - cur["end"] < merge_gap_s:
            cur["end"] = nxt["start"]
        if cur["end"] < cur["start"] + min_dur_s:
            raise ValueError(f"Subtitle cue {i+1} shorter than {min_dur_s:.2f}s after clamping: {cur}")
    if ordered and ordered[-1]["end"] < ordered[-1]["start"] + min_dur_s:
        ordered[-1]["end"] = ordered[-1]["start"] + min_dur_s
    return ordered


def build_ass_header(sub_cfg: dict[str, Any], width: int = 1920, height: int = 1080) -> str:
    def _style_line(name: str, st: dict[str, Any]) -> str:
        return (
            f"Style: {name},{st.get('font_name','Segoe UI')},{int(st.get('font_size',44))},"
            f"{st.get('primary_colour','&H00F5F5F5')},&H000000FF,"
            f"{st.get('outline_colour','&H00000000')},{st.get('back_colour','&H80000000')},"
            f"{int(st.get('bold',-1))},{int(st.get('italic',0))},0,0,100,100,"
            f"{float(st.get('spacing',0.4))},0,1,{float(st.get('outline',1.6))},{float(st.get('shadow',1.0))},"
            f"{int(st.get('alignment',2))},{int(st.get('margin_l',80))},{int(st.get('margin_r',80))},"
            f"{int(st.get('margin_v',22))},1"
        )

    narr_line = _style_line("Narrator", sub_cfg.get("narrator", {}))
    dial_line = _style_line("Dialogue", sub_cfg.get("dialogue", {}))
    return (
        "[Script Info]\n"
        "ScriptType: v4.00+\n"
        f"PlayResX: {width}\n"
        f"PlayResY: {height}\n"
        "WrapStyle: 0\n"
        "ScaledBorderAndShadow: yes\n\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, "
        "Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"{narr_line}\n"
        f"{dial_line}\n\n"
        "[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )


def validate_srt_file(srt_path: Path, ass_path: Optional[Path] = None) -> dict[str, Any]:
    """Validate UTF-8 no-BOM SRT (CRLF/LF safe), monotonic non-overlapping times, optional ASS parity."""
    raw = srt_path.read_bytes()
    has_bom = raw.startswith(b"\xef\xbb\xbf")
    text = raw.decode("utf-8-sig" if has_bom else "utf-8").replace("\r\n", "\n").strip()
    blocks = [b.strip() for b in text.split("\n\n") if b.strip()]

    def _parse_ts(ts: str) -> float:
        hms, ms = ts.strip().split(",")
        h, m, s = hms.split(":")
        return int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000.0

    prev_end = -1.0
    overlaps = 0
    invalid_order = 0
    last_end = 0.0
    for blk in blocks:
        lines = blk.splitlines()
        if len(lines) < 3 or "-->" not in lines[1]:
            invalid_order += 1
            continue
        t1, t2 = [_parse_ts(x) for x in lines[1].split("-->")]
        if t1 < prev_end - 0.002:
            overlaps += 1
        if t2 <= t1:
            invalid_order += 1
        prev_end = t2
        last_end = max(last_end, t2)

    ass_count = None
    ass_match = True
    if ass_path and ass_path.exists():
        ass_txt = ass_path.read_text(encoding="utf-8")
        ass_count = sum(1 for ln in ass_txt.splitlines() if ln.startswith("Dialogue:"))
        ass_match = ass_count == len(blocks)

    ok = (not has_bom) and overlaps == 0 and invalid_order == 0 and ass_match and len(blocks) > 0
    return {
        "ok": ok,
        "has_bom": has_bom,
        "srt_blocks": len(blocks),
        "ass_cues": ass_count,
        "ass_parity_ok": ass_match,
        "overlaps": overlaps,
        "invalid_order": invalid_order,
        "last_end_s": round(last_end, 3),
    }


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
