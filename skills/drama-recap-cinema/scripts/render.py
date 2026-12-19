#!/usr/bin/env python3
"""
CLI (`drama-recap-render`): Frame-accurate cinematic drama recap assembler & mastering engine.
Supports:
  - Config-driven video transform (180-deg flip, mirror fix, zoom crop, CAS sharpen, 2.35:1 letterbox)
  - Exact integer-frame 30fps CFR clipping with resumable clip cache
  - Multi-movement BGM crossfades + smooth cosine ducking to 0.0 during original dialogue windows
  - Adaptive original dialogue RMS leveling + SFX placement
  - Linear ebur128 gain normalization + `alimiter=level=disabled:limit=0.750` (AAC true-peak safe)
  - Burned-in ASS primary subtitles (Windows-safe relative cwd) + synced secondary review SRT + YouTube kit
  - `--only-hook`, `--audio-remux`, `--dry-run`, and fully offline `--selftest`
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Optional

import numpy as np

try:
    from .common import (
        build_ass_header,
        build_video_filter,
        decode_stereo,
        find_ffmpeg,
        fmt_ass,
        fmt_chap,
        fmt_srt,
        load_preset,
        measure_active_rms,
        measure_ebur128,
        normalize_cues_no_overlap,
        parse_align,
        place_audio,
        probe_media_info,
        resolve_path,
        resolve_project_root,
        write_json,
        write_wav_16,
    )
    from .common import find_span
    from .tools import run_qa
except ImportError:
    from common import (  # type: ignore
        build_ass_header,
        build_video_filter,
        decode_stereo,
        find_ffmpeg,
        find_span,
        fmt_ass,
        fmt_chap,
        fmt_srt,
        load_preset,
        measure_active_rms,
        measure_ebur128,
        normalize_cues_no_overlap,
        parse_align,
        place_audio,
        probe_media_info,
        resolve_path,
        resolve_project_root,
        write_json,
        write_wav_16,
    )
    from tools import run_qa  # type: ignore


def _render_clip(
    ffmpeg: str,
    src_vid: Path,
    src_start: float,
    frames: int,
    out_path: Path,
    video_cfg: dict[str, Any],
    fade_in_s: float = 0.0,
    fade_out_s: float = 0.0,
) -> None:
    if out_path.exists() and out_path.stat().st_size > 10000:
        # Check exact frame count using ffprobe if available, else trust existing clip size/duration
        try:
            info = probe_media_info(out_path)
            target_d = frames / float(video_cfg.get("fps", 30))
            if abs(float(info["duration"]) - target_d) < 0.05:
                return
        except Exception:
            pass

    pre_seek = max(0.0, src_start - 1.5)
    post_seek = src_start - pre_seek
    vf = build_video_filter(video_cfg, fade_in_s=fade_in_s, fade_out_s=fade_out_s, frames=frames)
    cmd = [
        ffmpeg, "-y",
        "-ss", f"{pre_seek:.3f}", "-i", str(src_vid),
        "-ss", f"{post_seek:.3f}", "-frames:v", str(frames),
        "-vf", vf, "-an",
        "-c:v", "libx264",
        "-preset", str(video_cfg.get("clip_preset_x264", "medium")),
        "-crf", str(int(video_cfg.get("clip_crf", 15))),
        "-video_track_timescale", "15360",
        str(out_path), "-loglevel", "error",
    ]
    subprocess.run(cmd, check=True)


def _write_publish_kit(
    out_path: Path,
    manifest: dict[str, Any],
    chapters: list[tuple[str, str]],
    used_bgm_keys: list[str],
    used_sfx_keys: list[str],
) -> None:
    alt_lines = "\n".join(f"- {t}" for t in manifest.get("alt_titles_en", [])) or "- (add alternative titles)"
    chap_lines = "\n".join(f"{ts} {title}" for ts, title in chapters)
    bgm_cfg = manifest.get("bgm_tracks", {})
    sfx_cfg = manifest.get("sfx_tracks", {})
    bgm_credits = "\n".join(
        f"{i}. {bgm_cfg.get(k, {}).get('credit', k)}" for i, k in enumerate(used_bgm_keys, 1)
    ) or "- (none)"
    sfx_credits = "\n".join(
        f"- {sfx_cfg.get(k, {}).get('credit', k)}" for k in used_sfx_keys
    ) or "- (none)"
    txt = (
        "========================================\n"
        f"{manifest.get('project_name', 'Drama Recap')} — YouTube Publish Kit\n"
        "========================================\n\n"
        "[Primary Title]\n"
        f"{manifest.get('project_title_en', '')}\n\n"
        "[Alternative Titles]\n"
        f"{alt_lines}\n\n"
        "[Chapters]\n"
        f"{chap_lines}\n\n"
        "[Description]\n"
        f"{manifest.get('description_summary_en', '')}\n\n"
        "[Music Credits]\n"
        f"{bgm_credits}\n\n"
        "[Sound Effects]\n"
        f"{sfx_credits}\n"
    )
    out_path.write_text(txt, encoding="utf-8")


def render_episode(
    manifest_path: Path,
    preset_override: Optional[str] = None,
    only_hook: bool = False,
    dry_run: bool = False,
    audio_remux: bool = False,
    output_override: Optional[Path] = None,
) -> dict[str, Any]:
    ffmpeg = find_ffmpeg()
    project_root = resolve_project_root(manifest_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    preset_ref = preset_override or manifest.get("preset", "cinema_mystery_235")
    preset = load_preset(preset_ref, manifest.get("preset_overrides"))

    vcfg = preset["video"]
    acfg = preset["audio"]
    scfg = preset["subtitles"]
    fps = int(vcfg.get("fps", 30))
    sr = int(acfg.get("sample_rate", 48000))

    src_vid = resolve_path(project_root, manifest["source_video"])
    if not src_vid.exists():
        raise FileNotFoundError(f"Source video not found: {src_vid}")

    dir_audio = project_root / "03_audio"
    dir_vo = dir_audio / "vo_blocks"
    dir_board = project_root / "04_storyboard"
    dir_clips = dir_board / ("hook_clips" if only_hook else "clips")
    dir_out = project_root / "05_output"
    for d in (dir_audio, dir_board, dir_clips, dir_out):
        d.mkdir(parents=True, exist_ok=True)

    acts = [a for a in manifest["acts"] if (not only_hook or a.get("is_hook"))]
    if not acts:
        raise ValueError("No matching acts found (check is_hook flag when using --only-hook).")

    default_mp4_name = manifest.get("output_hook_video_name", "hook_final.mp4") if only_hook else manifest.get("output_video_name", "episode_final.mp4")
    default_srt_name = manifest.get("output_hook_srt_name", "hook_review.srt") if only_hook else manifest.get("output_review_srt_name", "episode_review.srt")
    final_mp4 = output_override.resolve() if output_override else (dir_out / default_mp4_name)
    zh_srt_path = dir_out / default_srt_name
    tag = "hook" if only_hook else "full"
    ass_path = dir_board / f"{tag}_primary.ass"
    en_srt_path = dir_board / f"{tag}_primary.srt"

    bgm_tracks = manifest.get("bgm_tracks", {})
    sfx_tracks = manifest.get("sfx_tracks", {})

    # 1. Build frame-exact timeline
    timeline_clips: list[Path] = []
    cues: list[dict[str, Any]] = []
    vo_events: list[tuple[Path, float]] = []
    orig_events: list[tuple[float, float, float]] = []
    bgm_spans: list[tuple[str, float, float, float]] = []
    sfx_events: list[tuple[str, Path, float, float, Optional[float]]] = []
    chapters: list[tuple[str, str]] = []
    used_bgm_keys: list[str] = []
    used_sfx_keys: list[str] = []

    t_cursor = 0.0
    clip_idx = 1

    for act in acts:
        chapters.append((fmt_chap(t_cursor), act.get("chapter_title", act.get("act", "Act"))))
        cur_bgm = act.get("bgm")
        cur_bgm_off = float(act.get("bgm_offset_s", 0.0))
        act_span_start = t_cursor

        for blk in act["blocks"]:
            btype = blk["type"]
            if btype == "vo":
                bid = blk["id"]
                mp3_p = dir_vo / f"{bid}.mp3"
                align_p = dir_vo / f"{bid}_align.json"
                if not mp3_p.exists() or not align_p.exists():
                    raise FileNotFoundError(f"Missing synthesized VO or alignment for {bid}: {mp3_p} / {align_p}")
                full_s, cs, ce = parse_align(align_p)
                vo_dur = float(ce[-1])
                pre = float(blk.get("pre_pad", 0.30))
                post = float(blk.get("post_pad", 0.30))

                if blk.get("bgm_override") and blk["bgm_override"] != cur_bgm:
                    if cur_bgm and t_cursor > act_span_start:
                        bgm_spans.append((cur_bgm, act_span_start, t_cursor, cur_bgm_off))
                    cur_bgm = blk["bgm_override"]
                    cur_bgm_off = float(blk.get("bgm_override_offset_s", 0.0))
                    act_span_start = t_cursor

                if blk.get("pre_sfx"):
                    sx = blk["pre_sfx"]
                    sk = sx["key"]
                    if sk in sfx_tracks:
                        sp = resolve_path(project_root, sfx_tracks[sk]["path"])
                        sfx_events.append((sk, sp, t_cursor + pre - float(sx.get("lead_s", 0.06)), float(sx.get("gain", 0.14)), sx.get("dur_cap_s")))
                        if sk not in used_sfx_keys:
                            used_sfx_keys.append(sk)

                blk_frames = max(len(blk["broll"]), int(round((pre + vo_dur + post) * fps)))
                blk_dur = blk_frames / float(fps)
                vo_start = t_cursor + pre
                vo_events.append((mp3_p, vo_start))

                for sx in blk.get("sfx", []):
                    sk = sx["key"]
                    if sk in sfx_tracks:
                        sp = resolve_path(project_root, sfx_tracks[sk]["path"])
                        sfx_events.append((sk, sp, t_cursor + float(sx.get("offset_s", 0.0)), float(sx.get("gain", 0.11)), sx.get("dur_cap_s")))
                        if sk not in used_sfx_keys:
                            used_sfx_keys.append(sk)

                pos = 0
                for cl in blk.get("clauses", []):
                    st, en_t, pos = find_span(full_s, cs, ce, cl["needle"], pos)
                    cues.append({
                        "style": "Narrator",
                        "start": vo_start + st,
                        "end": vo_start + en_t + 0.10,
                        "en": cl["en"],
                        "zh": cl["zh"],
                    })

                broll_list = blk["broll"]
                n_shots = len(broll_list)
                base_f = blk_frames // n_shots
                rem_f = blk_frames % n_shots
                for s_j, src_ss in enumerate(broll_list):
                    nf = base_f + (1 if s_j < rem_f else 0)
                    out_clip = dir_clips / f"clip_{clip_idx:03d}_{bid}_{s_j+1}.mp4"
                    fi = float(blk.get("fade_in_s", 0.0)) if s_j == 0 else 0.0
                    fo = float(blk.get("fade_out_s", 0.0)) if s_j == n_shots - 1 else 0.0
                    if not dry_run and not audio_remux:
                        _render_clip(ffmpeg, src_vid, float(src_ss), nf, out_clip, vcfg, fade_in_s=fi, fade_out_s=fo)
                    timeline_clips.append(out_clip)
                    clip_idx += 1

                t_cursor += blk_dur

            elif btype == "orig":
                oid = blk["id"]
                if blk.get("pre_sfx"):
                    sx = blk["pre_sfx"]
                    sk = sx["key"]
                    if sk in sfx_tracks:
                        sp = resolve_path(project_root, sfx_tracks[sk]["path"])
                        sfx_events.append((sk, sp, max(0.0, t_cursor - float(sx.get("lead_s", 1.3))), float(sx.get("gain", 0.08)), sx.get("dur_cap_s")))
                        if sk not in used_sfx_keys:
                            used_sfx_keys.append(sk)

                for c_j, clip_cfg in enumerate(blk.get("clips", [])):
                    raw_d = float(clip_cfg["src_end"]) - float(clip_cfg["src_start"])
                    nf = max(1, int(round(raw_d * fps)))
                    exact_d = nf / float(fps)
                    out_clip = dir_clips / f"clip_{clip_idx:03d}_{oid}_{c_j+1}.mp4"
                    if not dry_run and not audio_remux:
                        _render_clip(ffmpeg, src_vid, float(clip_cfg["src_start"]), nf, out_clip, vcfg)
                    timeline_clips.append(out_clip)
                    clip_idx += 1

                    orig_events.append((float(clip_cfg["src_start"]), exact_d, t_cursor))
                    for q in clip_cfg.get("cues", []):
                        cues.append({
                            "style": "Dialogue",
                            "start": t_cursor + float(q["rel_start"]),
                            "end": t_cursor + min(exact_d - 0.04, float(q["rel_end"])),
                            "en": q["en"],
                            "zh": q["zh"],
                        })
                    t_cursor += exact_d

        if cur_bgm and t_cursor > act_span_start:
            bgm_spans.append((cur_bgm, act_span_start, t_cursor, cur_bgm_off))

    for bk, _, _, _ in bgm_spans:
        if bk not in used_bgm_keys:
            used_bgm_keys.append(bk)

    total_dur = t_cursor
    norm_cues = normalize_cues_no_overlap(
        cues,
        merge_gap_s=float(scfg.get("merge_gap_s", 0.35)),
        min_dur_s=float(scfg.get("min_cue_dur_s", 0.35)),
    )

    if dry_run:
        return {
            "dry_run": True,
            "preset": preset["preset_name"],
            "only_hook": only_hook,
            "total_duration_s": round(total_dur, 2),
            "clip_count": len(timeline_clips),
            "cue_count": len(norm_cues),
            "bgm_spans": len(bgm_spans),
            "chapters": chapters,
        }

    # 2. Write ASS + primary SRT + secondary review SRT (UTF-8 no BOM)
    ass_header = build_ass_header(scfg, width=int(vcfg.get("width", 1920)), height=int(vcfg.get("height", 1080)))
    ass_lines, en_srt_lines, zh_srt_lines = [], [], []
    for idx, c in enumerate(norm_cues, 1):
        en_ass = c["en"].replace("\n", "\\N")
        ass_lines.append(f"Dialogue: 0,{fmt_ass(c['start'])},{fmt_ass(c['end'])},{c['style']},,0,0,0,,{en_ass}")
        en_srt_lines.append(f"{idx}\n{fmt_srt(c['start'])} --> {fmt_srt(c['end'])}\n{c['en']}\n")
        zh_srt_lines.append(f"{idx}\n{fmt_srt(c['start'])} --> {fmt_srt(c['end'])}\n{c['zh']}\n")

    ass_path.write_text(ass_header + "\n".join(ass_lines) + "\n", encoding="utf-8")
    en_srt_path.write_text("\n".join(en_srt_lines), encoding="utf-8")
    zh_srt_path.write_text("\n".join(zh_srt_lines), encoding="utf-8")

    # 3. Build 3-track cinematic audio mix + linear LUFS normalization
    total_samples = int(round(total_dur * sr))
    vo_bus = np.zeros((total_samples, 2), dtype=np.float64)
    orig_bus = np.zeros((total_samples, 2), dtype=np.float64)
    bgm_bus = np.zeros((total_samples, 2), dtype=np.float64)
    sfx_bus = np.zeros((total_samples, 2), dtype=np.float64)

    ref_rms_vals = []
    for vp, st in vo_events:
        pcm = decode_stereo(vp, sr=sr)
        ref_rms_vals.append(measure_active_rms(pcm))
        place_audio(
            vo_bus, pcm, st, sr=sr, gain=1.0,
            fade_in=float(acfg.get("vo_edge_fade_in_s", 0.015)),
            fade_out=float(acfg.get("vo_edge_fade_out_s", 0.025)),
        )
    target_speech_rms = float(np.median(ref_rms_vals)) if ref_rms_vals else 0.058

    orig_min_g = float(acfg.get("orig_min_gain", 0.85))
    orig_max_g = float(acfg.get("orig_max_gain", 1.88))
    for src_ss, dur, g_st in orig_events:
        pcm = decode_stereo(src_vid, sr=sr, ss=src_ss, dur=dur)
        act_rms = measure_active_rms(pcm, thresh=0.006)
        gain = max(orig_min_g, min(orig_max_g, target_speech_rms / max(act_rms, 1e-5)))
        place_audio(
            orig_bus, pcm, g_st, sr=sr, gain=gain,
            fade_in=float(acfg.get("orig_edge_fade_in_s", 0.045)),
            fade_out=float(acfg.get("orig_edge_fade_out_s", 0.060)),
        )

    target_bgm_rms = 10.0 ** (float(acfg.get("bgm_bed_dbfs", -38.2)) / 20.0)
    bgm_decoded: dict[str, np.ndarray] = {}
    for bk in used_bgm_keys:
        if bk not in bgm_tracks:
            continue
        bp = resolve_path(project_root, bgm_tracks[bk]["path"])
        if not bp.exists():
            raise FileNotFoundError(f"BGM file not found for {bk}: {bp}")
        raw = decode_stereo(bp, sr=sr)
        rms = float(np.sqrt(np.mean(raw**2) + 1e-12))
        bgm_decoded[bk] = raw * (target_bgm_rms / rms)

    xfade_s = float(acfg.get("act_crossfade_s", 1.4))
    for span_i, (bkey, st_s, en_s, src_off) in enumerate(bgm_spans):
        if bkey not in bgm_decoded:
            continue
        track = bgm_decoded[bkey]
        n_want = int(round((en_s - st_s) * sr))
        s_off = int(round(src_off * sr)) % len(track)
        if s_off + n_want <= len(track):
            seg = track[s_off : s_off + n_want].copy()
        else:
            chunks = [track[s_off:]]
            rem = n_want - len(chunks[0])
            while rem > 0:
                take = track[: min(rem, len(track))]
                chunks.append(take)
                rem -= len(take)
            seg = np.vstack(chunks)
        fi = 0.45 if span_i == 0 else xfade_s
        fo = xfade_s if span_i < len(bgm_spans) - 1 else 1.50
        place_audio(bgm_bus, seg, st_s, sr=sr, gain=1.0, fade_in=fi, fade_out=fo)

    # Cosine ducking to 0.0 during every original dialogue window
    bgm_env = np.ones(total_samples, dtype=np.float64)
    duck_out = float(acfg.get("duck_fade_out_s", 0.42))
    duck_in = float(acfg.get("duck_fade_in_s", 0.46))
    for _, dur, g_st in orig_events:
        g_en = g_st + dur
        d_s0 = max(0, int(round((g_st - duck_out) * sr)))
        d_s1 = max(0, int(round((g_st - 0.02) * sr)))
        u_s0 = min(total_samples, int(round((g_en + 0.02) * sr)))
        u_s1 = min(total_samples, int(round((g_en + duck_in) * sr)))
        if d_s1 > d_s0:
            t = np.linspace(0.0, np.pi, d_s1 - d_s0)
            bgm_env[d_s0:d_s1] = np.minimum(bgm_env[d_s0:d_s1], 0.5 * (1.0 + np.cos(t)))
        bgm_env[d_s1:u_s0] = 0.0
        if u_s1 > u_s0:
            t = np.linspace(0.0, np.pi, u_s1 - u_s0)
            bgm_env[u_s0:u_s1] = np.minimum(bgm_env[u_s0:u_s1], 0.5 * (1.0 - np.cos(t)))
    bgm_bus *= bgm_env[:, None]

    for _, sp, st, gn, dcap in sfx_events:
        if sp.exists():
            pcm = decode_stereo(sp, sr=sr, dur=dcap)
            place_audio(sfx_bus, pcm, st, sr=sr, gain=gn, fade_in=0.02, fade_out=0.20)

    mix = vo_bus + orig_bus + bgm_bus + sfx_bus
    peak = float(np.max(np.abs(mix)))
    if peak > 0.92:
        mix *= 0.92 / peak

    raw_wav = dir_audio / f"{tag}_mix_raw.wav"
    master_wav = dir_audio / f"{tag}_master_audio.wav"
    write_wav_16(mix, raw_wav, sr=sr)

    in_loud = measure_ebur128(raw_wav)
    in_lufs = in_loud["integrated_lufs"] if in_loud["integrated_lufs"] is not None else -22.0
    gain_db = float(acfg.get("target_lufs", -14.0)) - in_lufs
    lim = float(acfg.get("limiter_linear_limit", 0.75))
    atk = int(acfg.get("limiter_attack_ms", 4))
    rel = int(acfg.get("limiter_release_ms", 60))

    subprocess.run(
        [
            ffmpeg, "-y", "-i", str(raw_wav),
            "-af", f"volume={gain_db:.2f}dB,alimiter=level=disabled:limit={lim:.3f}:attack={atk}:release={rel}",
            "-ar", str(sr), "-ac", "2", "-c:a", "pcm_s16le", str(master_wav), "-loglevel", "error",
        ],
        check=True,
    )

    aac_br = str(acfg.get("aac_bitrate", "192k"))
    if audio_remux and final_mp4.exists():
        tmp_remux = dir_board / f"_remux_{tag}.mp4"
        subprocess.run(
            [
                ffmpeg, "-y", "-i", str(final_mp4), "-i", str(master_wav),
                "-map", "0:v:0", "-map", "1:a:0",
                "-c:v", "copy", "-c:a", "aac", "-b:a", aac_br, "-ar", str(sr),
                "-movflags", "+faststart", "-shortest", str(tmp_remux), "-loglevel", "error",
            ],
            check=True,
        )
        os.replace(tmp_remux, final_mp4)
    else:
        concat_txt = dir_board / f"{tag}_concat.txt"
        concat_txt.write_text("\n".join(f"file '{p.as_posix()}'" for p in timeline_clips) + "\n", encoding="utf-8")
        nosub_mp4 = dir_board / f"{tag}_nosub.mp4"
        subprocess.run(
            [ffmpeg, "-y", "-f", "concat", "-safe", "0", "-i", str(concat_txt), "-c:v", "copy", str(nosub_mp4), "-loglevel", "error"],
            check=True,
        )
        # Use cwd=dir_board and relative ass filename to prevent Windows drive-letter/path escaping issues
        subprocess.run(
            [
                ffmpeg, "-y",
                "-i", nosub_mp4.name,
                "-i", str(master_wav),
                "-map", "0:v:0", "-map", "1:a:0",
                "-vf", f"ass={ass_path.name}",
                "-c:v", "libx264",
                "-profile:v", str(vcfg.get("profile", "high")),
                "-level", str(vcfg.get("level", "4.1")),
                "-preset", str(vcfg.get("preset_x264", "medium")),
                "-crf", str(int(vcfg.get("crf", 18))),
                "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", aac_br, "-ar", str(sr),
                "-movflags", "+faststart", "-shortest",
                str(final_mp4), "-loglevel", "error",
            ],
            cwd=str(dir_board),
            check=True,
        )

    if not only_hook:
        _write_publish_kit(dir_out / "YouTube_publish_kit.txt", manifest, chapters, used_bgm_keys, used_sfx_keys)

    return {
        "ok": True,
        "preset": preset["preset_name"],
        "only_hook": only_hook,
        "audio_remux": audio_remux,
        "output_mp4": str(final_mp4),
        "review_srt": str(zh_srt_path),
        "primary_ass": str(ass_path),
        "total_duration_s": round(total_dur, 2),
        "clip_count": len(timeline_clips),
        "cue_count": len(norm_cues),
        "raw_mix_lufs": round(in_lufs, 2),
        "applied_gain_db": round(gain_db, 2),
    }


def _make_fake_align(text: str, total_dur: float) -> dict[str, Any]:
    chars = list(text)
    n = max(1, len(chars))
    step = total_dur / n
    starts = [round(i * step, 4) for i in range(n)]
    ends = [round((i + 1) * step, 4) for i in range(n)]
    return {"characters": chars, "character_start_times_seconds": starts, "character_end_times_seconds": ends}


def run_selftest() -> int:
    """Offline end-to-end self-test verifying 1080p/30fps render, 2.35:1 mask, BGM ducking, -14 LUFS & QA."""
    ffmpeg = find_ffmpeg()
    with tempfile.TemporaryDirectory(prefix="drama_selftest_") as tmp:
        proj = Path(tmp) / "proj"
        for rel in ["01_source", "02_script", "03_audio/vo_blocks", "04_storyboard", "05_output"]:
            (proj / rel).mkdir(parents=True, exist_ok=True)

        # Generate 12s synthetic 1080p rotated footage with mock subtitle bar at top (becomes bottom after flip_180)
        src_vid = proj / "01_source" / "episode_01.mp4"
        subprocess.run(
            [
                ffmpeg, "-y",
                "-f", "lavfi", "-i", "testsrc2=size=1920x1080:rate=30:duration=12",
                "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=12",
                "-vf", "drawbox=x=300:y=60:w=1320:h=55:color=white@1:t=fill",
                "-af", "volume=0.06",
                "-c:v", "libx264", "-preset", "ultrafast", "-crf", "24", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "128k", str(src_vid), "-loglevel", "error",
            ],
            check=True,
        )
        # Generate synthetic BGM & SFX
        bgm1 = proj / "01_source" / "bgm_1.mp3"
        bgm2 = proj / "01_source" / "bgm_2.mp3"
        sfx1 = proj / "01_source" / "sfx_thud.mp3"
        for p, freq, d, vol in [(bgm1, 196, 15, 0.25), (bgm2, 261, 15, 0.25), (sfx1, 85, 0.5, 0.5)]:
            subprocess.run(
                [ffmpeg, "-y", "-f", "lavfi", "-i", f"sine=frequency={freq}:sample_rate=48000:duration={d}",
                 "-af", f"volume={vol}", "-c:a", "libmp3lame", "-q:a", "5", str(p), "-loglevel", "error"],
                check=True,
            )

        # Generate synthetic VO blocks with matching character alignments
        vo1_text = "Deep inside the sealed fortress, an unseen monster broke loose."
        vo2_text = "Four deadly clues were already waiting in the shadows."
        for bid, txt, dur in [("hook_vo_01", vo1_text, 4.0), ("vo_01", vo2_text, 3.6)]:
            vp = proj / "03_audio" / "vo_blocks" / f"{bid}.mp3"
            subprocess.run(
                [ffmpeg, "-y", "-f", "lavfi", "-i", f"sine=frequency=320:sample_rate=48000:duration={dur}",
                 "-af", "volume=0.14,tremolo=f=4.5:d=0.6", "-c:a", "libmp3lame", "-q:a", "5", str(vp), "-loglevel", "error"],
                check=True,
            )
            write_json(proj / "03_audio" / "vo_blocks" / f"{bid}_align.json", _make_fake_align(txt, dur))

        manifest = {
            "project_name": "selftest_drama",
            "project_title_en": "Selftest Drama Recap",
            "preset": "cinema_mystery_235",
            "preset_overrides": {"video": {"preset_x264": "ultrafast", "clip_preset_x264": "ultrafast"}},
            "source_video": "01_source/episode_01.mp4",
            "output_video_name": "selftest_out.mp4",
            "output_review_srt_name": "selftest_zh.srt",
            "bgm_tracks": {
                "BGM_A": {"path": "01_source/bgm_1.mp3", "credit": "Selftest BGM A"},
                "BGM_B": {"path": "01_source/bgm_2.mp3", "credit": "Selftest BGM B"},
            },
            "sfx_tracks": {
                "THUD": {"path": "01_source/sfx_thud.mp3", "credit": "Selftest SFX"},
            },
            "acts": [
                {
                    "act": "Hook",
                    "is_hook": True,
                    "chapter_title": "Hook: Selftest",
                    "bgm": "BGM_A",
                    "blocks": [
                        {
                            "type": "vo",
                            "id": "hook_vo_01",
                            "pre_pad": 0.3,
                            "post_pad": 0.2,
                            "text": vo1_text,
                            "clauses": [
                                {"en": "Deep inside the sealed fortress,", "zh": "在封闭的堡垒深处，", "needle": "Deep inside the sealed fortress,"},
                                {"en": "an unseen monster broke loose.", "zh": "一头未知的魔兽破土而出。", "needle": "an unseen monster broke loose."},
                            ],
                            "broll": [0.5, 2.5],
                        },
                        {
                            "type": "orig",
                            "id": "hook_orig_01",
                            "pre_sfx": {"key": "THUD", "lead_s": 0.05, "gain": 0.12},
                            "clips": [
                                {
                                    "src_start": 4.0,
                                    "src_end": 7.0,
                                    "cues": [
                                        {"rel_start": 0.3, "rel_end": 2.7, "en": "“Isn't our meeting fate?”", "zh": "[测试角色] 「我们的相遇难道不是命运吗？」"}
                                    ],
                                }
                            ],
                        },
                    ],
                },
                {
                    "act": "Act 1",
                    "chapter_title": "Act 1: Clue #1",
                    "bgm": "BGM_B",
                    "blocks": [
                        {
                            "type": "vo",
                            "id": "vo_01",
                            "pre_pad": 0.2,
                            "post_pad": 0.5,
                            "fade_out_s": 0.4,
                            "text": vo2_text,
                            "clauses": [
                                {"en": "Four deadly clues were already\nwaiting in the shadows.", "zh": "四个致命伏笔早已潜伏在暗处。", "needle": vo2_text},
                            ],
                            "broll": [7.5, 9.5],
                        }
                    ],
                },
            ],
        }
        mp = proj / "02_script" / "episode_manifest.json"
        write_json(mp, manifest)

        res = render_episode(mp)
        qa = run_qa(
            video_path=Path(res["output_mp4"]),
            srt_path=Path(res["review_srt"]),
            out_dir=proj / "05_output" / "qa",
            ass_path=Path(res["primary_ass"]),
            sample_audio=True,
        )
        print(json.dumps({"render": res, "qa": qa}, ensure_ascii=False, indent=2))
        return 0 if qa["ok"] else 1


def main() -> None:
    parser = argparse.ArgumentParser(prog="drama-recap-render", description="Render cinematic drama recap video.")
    parser.add_argument("--manifest", help="Path to episode_manifest.json.")
    parser.add_argument("--preset", help="Override built-in preset name or JSON file path.")
    parser.add_argument("--only-hook", action="store_true", help="Render only acts flagged is_hook=true.")
    parser.add_argument("--dry-run", action="store_true", help="Validate timeline/cues without encoding.")
    parser.add_argument("--audio-remux", action="store_true", help="Rebuild audio mix and remux onto existing MP4 (-c:v copy).")
    parser.add_argument("--output", help="Override output MP4 path.")
    parser.add_argument("--selftest", action="store_true", help="Run offline end-to-end synthetic self-test.")
    args = parser.parse_args()

    if args.selftest:
        sys.exit(run_selftest())
    if not args.manifest:
        parser.error("--manifest is required unless --selftest is specified.")

    try:
        res = render_episode(
            manifest_path=Path(args.manifest).resolve(),
            preset_override=args.preset,
            only_hook=bool(args.only_hook),
            dry_run=bool(args.dry_run),
            audio_remux=bool(args.audio_remux),
            output_override=Path(args.output).resolve() if args.output else None,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
