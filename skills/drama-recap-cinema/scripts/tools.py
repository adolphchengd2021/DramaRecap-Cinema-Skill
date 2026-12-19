#!/usr/bin/env python3
"""
CLI utility (`drama-recap-tools`) for drama-recap-cinema:
  - check-env     : Verify Python, FFmpeg/FFprobe, fonts, optional Whisper, and API key presence
  - init-project  : Scaffold a 5-folder episode workspace with preset & manifest template
  - probe-video   : Inspect source video metadata + generate subtitle mask guide & 16-frame overview
  - pin-orig      : Run local Whisper word_timestamps to pin exact original dialogue start/end seconds
  - qa            : Full media/ebur128/subtitle validation + 16/32-frame contact sheets + audio snippets
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

try:
    from .common import (
        EXAMPLES_DIR,
        find_ffmpeg,
        find_ffprobe,
        list_builtin_presets,
        load_preset,
        measure_ebur128,
        probe_media_info,
        validate_srt_file,
        write_json,
    )
except ImportError:
    from common import (  # type: ignore
        EXAMPLES_DIR,
        find_ffmpeg,
        find_ffprobe,
        list_builtin_presets,
        load_preset,
        measure_ebur128,
        probe_media_info,
        validate_srt_file,
        write_json,
    )


def _load_label_font(size: int = 18) -> ImageFont.ImageFont:
    candidates = [
        "C:/Windows/Fonts/arialbd.ttf",
        "C:/Windows/Fonts/segoeuib.ttf",
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ]
    for c in candidates:
        if os.path.exists(c):
            try:
                return ImageFont.truetype(c, size)
            except Exception:
                pass
    return ImageFont.load_default()


def _detect_fonts() -> list[str]:
    found: list[str] = []
    targets = ["segoeui", "georgia", "arial", "dejavusans", "liberation", "helvetica", "noto"]
    dirs = [
        Path("C:/Windows/Fonts"),
        Path("/System/Library/Fonts"),
        Path("/Library/Fonts"),
        Path("/usr/share/fonts"),
    ]
    seen: set[str] = set()
    for d in dirs:
        if not d.exists():
            continue
        for fp in d.rglob("*"):
            if fp.suffix.lower() not in {".ttf", ".otf", ".ttc"}:
                continue
            low = fp.name.lower()
            for t in targets:
                if t in low and fp.name not in seen:
                    seen.add(fp.name)
                    found.append(fp.name)
                    break
            if len(found) >= 24:
                return sorted(found)
    return sorted(found)


def _extract_grid(
    video_path: Path,
    timestamps: list[float],
    out_path: Path,
    cols: int = 4,
    w: int = 480,
    h: int = 270,
    extra_vf: str = "",
    guide_lines: bool = False,
) -> Path:
    ffmpeg = find_ffmpeg()
    rows = max(1, (len(timestamps) + cols - 1) // cols)
    canvas = Image.new("RGB", (cols * w, rows * h), (12, 12, 12))
    draw = ImageDraw.Draw(canvas)
    font = _load_label_font(18)

    with tempfile.TemporaryDirectory(prefix="drama_grid_") as tmpdir:
        tmp_jpg = Path(tmpdir) / "frame.jpg"
        for idx, t in enumerate(timestamps):
            if tmp_jpg.exists():
                tmp_jpg.unlink()
            vf_parts = [p for p in [extra_vf, f"scale={w}:{h}"] if p]
            subprocess.run(
                [
                    ffmpeg, "-y", "-ss", f"{max(0.0, t):.2f}", "-i", str(video_path),
                    "-frames:v", "1", "-vf", ",".join(vf_parts), "-q:v", "3",
                    str(tmp_jpg), "-loglevel", "error",
                ],
                check=False,
            )
            if not tmp_jpg.exists():
                continue
            im = Image.open(tmp_jpg).convert("RGB")
            r, c = divmod(idx, cols)
            if guide_lines:
                gd = ImageDraw.Draw(im)
                for y_ref, col_name in [(100, "cyan"), (136, "yellow"), (920, "magenta"), (944, "yellow"), (975, "lime"), (1010, "cyan")]:
                    yy = int(round(y_ref * h / 1080.0))
                    gd.line([(0, yy), (w, yy)], fill=col_name, width=1)
                    gd.text((4, max(0, yy - 12)), f"y={y_ref}", fill=col_name)
            canvas.paste(im, (c * w, r * h))
            mm, ss = divmod(int(t), 60)
            draw.rectangle([c * w + 4, r * h + 4, c * w + 88, r * h + 28], fill=(0, 0, 0))
            draw.text((c * w + 8, r * h + 6), f"{mm:02d}:{ss:02d}", fill=(255, 230, 60), font=font)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_path, quality=88)
    return out_path


def cmd_check_env(args: argparse.Namespace) -> int:
    report: dict[str, Any] = {
        "os": platform.platform(),
        "python": sys.version.split()[0],
        "ffmpeg": None,
        "ffprobe": find_ffprobe(),
        "whisper_installed": False,
        "elevenlabs_api_key_set": bool(os.environ.get("ELEVENLABS_API_KEY", "").strip()),
        "builtin_presets": list_builtin_presets(),
        "detected_fonts_sample": _detect_fonts()[:16],
    }
    try:
        report["ffmpeg"] = find_ffmpeg()
    except Exception as exc:
        report["ffmpeg_error"] = str(exc)
    try:
        import whisper  # type: ignore  # noqa: F401

        report["whisper_installed"] = True
    except Exception:
        report["whisper_installed"] = False

    if args.output:
        write_json(Path(args.output), report)
        print(f"Environment report saved: {args.output}")
    else:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ffmpeg"] else 1


def cmd_init_project(args: argparse.Namespace) -> int:
    proj = Path(args.dir).resolve()
    for rel in ["01_source", "02_script", "03_audio/vo_blocks", "04_storyboard/clips", "05_output"]:
        (proj / rel).mkdir(parents=True, exist_ok=True)

    preset = load_preset(args.preset)
    preset_out = proj / "02_script" / "preset.json"
    write_json(preset_out, preset)

    manifest_src = EXAMPLES_DIR / "episode_minimal.json"
    manifest_data = json.loads(manifest_src.read_text(encoding="utf-8"))
    manifest_data["preset"] = preset["preset_name"]
    manifest_out = proj / "02_script" / "episode_manifest.json"
    if not manifest_out.exists() or args.force:
        write_json(manifest_out, manifest_data)

    result = {
        "project_dir": str(proj),
        "preset_file": str(preset_out),
        "manifest_file": str(manifest_out),
        "next_step": "Drop source video/BGM/SFX into 01_source/, run drama-recap-tools probe-video, edit 02_script/episode_manifest.json.",
    }
    if args.output:
        write_json(Path(args.output), result)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def cmd_probe_video(args: argparse.Namespace) -> int:
    video = Path(args.video).resolve()
    if not video.exists():
        print(f"ERROR: video not found: {video}", file=sys.stderr)
        return 1
    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    info = probe_media_info(video)
    dur = float(info["duration"])
    extra_vf = "hflip,vflip" if args.flip180 else ""

    if args.sample_times:
        guide_pts = [float(x.strip()) for x in args.sample_times.split(",") if x.strip()]
    else:
        guide_pts = [max(1.0, dur * frac) for frac in (0.12, 0.35, 0.62, 0.85)]

    overview_pts = [
        min(max(1.0, dur - 2.0), dur * (0.02 + 0.94 * i / 15.0))
        for i in range(16)
    ]

    mask_path = _extract_grid(
        video, guide_pts, out_dir / "mask_guides.jpg", cols=2, w=960, h=540, extra_vf=extra_vf, guide_lines=True
    )
    overview_path = _extract_grid(
        video, overview_pts, out_dir / "overview_16grid.jpg", cols=4, w=480, h=270, extra_vf=extra_vf, guide_lines=False
    )

    report = {
        "video": str(video),
        "info": info,
        "flip180_applied_in_preview": bool(args.flip180),
        "mask_guides": str(mask_path),
        "overview_16grid": str(overview_path),
    }
    out_json = Path(args.output).resolve() if args.output else (out_dir / "probe_report.json")
    write_json(out_json, report)
    print(f"Probe report saved: {out_json}")
    return 0


def cmd_pin_orig(args: argparse.Namespace) -> int:
    try:
        import whisper  # type: ignore
    except ImportError:
        print(
            "ERROR: openai-whisper is not installed. Run: pip install openai-whisper",
            file=sys.stderr,
        )
        return 1

    video = Path(args.video).resolve()
    ranges_path = Path(args.ranges).resolve()
    if not video.exists() or not ranges_path.exists():
        print("ERROR: --video or --ranges file does not exist.", file=sys.stderr)
        return 1

    ranges = json.loads(ranges_path.read_text(encoding="utf-8"))
    ffmpeg = find_ffmpeg()
    device = "cuda"
    try:
        import torch  # type: ignore

        device = "cuda" if torch.cuda.is_available() else "cpu"
    except Exception:
        device = "cpu"

    model = whisper.load_model(args.model, device=device)
    out: dict[str, Any] = {}
    with tempfile.TemporaryDirectory(prefix="drama_pin_") as tmpdir:
        tmp_wav = Path(tmpdir) / "clip.wav"
        for item in ranges:
            name = item["name"]
            a = float(item["start"])
            b = float(item["end"])
            subprocess.run(
                [
                    ffmpeg, "-y", "-ss", f"{a:.2f}", "-t", f"{max(0.5, b - a):.2f}",
                    "-i", str(video), "-ac", "1", "-ar", "16000", "-vn",
                    str(tmp_wav), "-loglevel", "error",
                ],
                check=True,
            )
            res = model.transcribe(
                str(tmp_wav),
                language=args.language,
                fp16=(device == "cuda"),
                word_timestamps=True,
                verbose=False,
                condition_on_previous_text=False,
            )
            segs = []
            for s in res.get("segments", []):
                ws = s.get("words") or []
                st = a + (ws[0]["start"] if ws else s["start"])
                en = a + (ws[-1]["end"] if ws else s["end"])
                txt = s["text"].strip()
                if txt:
                    segs.append({"start": round(float(st), 2), "end": round(float(en), 2), "text": txt})
            out[name] = segs

    out_path = Path(args.output).resolve()
    write_json(out_path, out)
    print(f"Word-level dialogue timestamps saved: {out_path}")
    return 0


def run_qa(
    video_path: Path,
    srt_path: Path,
    out_dir: Path,
    ass_path: Path | None = None,
    sample_audio: bool = False,
    target_lufs: float = -14.0,
    lufs_tol: float = 0.8,
    max_tp_dbfs: float = -1.0,
) -> dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    info = probe_media_info(video_path)
    loud = measure_ebur128(video_path)
    sub_check = validate_srt_file(srt_path, ass_path=ass_path)
    dur = float(info["duration"])

    grids: list[str] = []
    if dur < 95.0:
        pts = [min(max(0.5, dur - 1.0), 1.0 + (max(1.0, dur - 2.5)) * i / 15.0) for i in range(16)]
        p = _extract_grid(video_path, pts, out_dir / "qa_grid_hook.jpg", cols=4, w=480, h=270)
        grids.append(str(p))
    else:
        mid = dur * 0.5
        pts1 = [min(mid - 2.0, 10.0 + (mid - 15.0) * i / 15.0) for i in range(16)]
        pts2 = [min(dur - 2.0, mid + 5.0 + (dur - mid - 12.0) * i / 15.0) for i in range(16)]
        p1 = _extract_grid(video_path, pts1, out_dir / "qa_grid_part1.jpg", cols=4, w=480, h=270)
        p2 = _extract_grid(video_path, pts2, out_dir / "qa_grid_part2.jpg", cols=4, w=480, h=270)
        grids.extend([str(p1), str(p2)])

    audio_samples: list[str] = []
    if sample_audio:
        ffmpeg = find_ffmpeg()
        if dur < 95.0:
            windows = [("qa_audio_full.mp3", 0.0, dur)]
        else:
            windows = [
                ("qa_audio_seg1.mp3", min(max(0.0, dur * 0.08), dur - 10), min(60.0, dur * 0.15)),
                ("qa_audio_seg2.mp3", min(max(0.0, dur * 0.52), dur - 10), min(60.0, dur * 0.15)),
                ("qa_audio_seg3.mp3", max(0.0, dur - min(65.0, dur * 0.2)), min(65.0, dur * 0.2)),
            ]
        for fname, ss, t in windows:
            ap = out_dir / fname
            subprocess.run(
                [ffmpeg, "-y", "-ss", f"{ss:.2f}", "-t", f"{t:.2f}", "-i", str(video_path),
                 "-vn", "-ac", "1", "-ar", "24000", "-b:a", "64k", str(ap), "-loglevel", "error"],
                check=True,
            )
            audio_samples.append(str(ap))

    lufs_ok = loud["integrated_lufs"] is not None and abs(loud["integrated_lufs"] - target_lufs) <= lufs_tol
    tp_ok = loud["true_peak_dbfs"] is not None and loud["true_peak_dbfs"] <= max_tp_dbfs
    overall_ok = bool(lufs_ok and tp_ok and sub_check["ok"] and info["width"] >= 1280 and info["height"] >= 720)

    return {
        "ok": overall_ok,
        "video": str(video_path),
        "info": info,
        "loudness": loud,
        "checks": {
            "lufs_ok": lufs_ok,
            "true_peak_ok": tp_ok,
            "subtitles_ok": sub_check["ok"],
        },
        "subtitles": sub_check,
        "qa_grids": grids,
        "audio_samples": audio_samples,
    }


def cmd_qa(args: argparse.Namespace) -> int:
    report = run_qa(
        video_path=Path(args.video).resolve(),
        srt_path=Path(args.srt).resolve(),
        out_dir=Path(args.out_dir).resolve(),
        ass_path=Path(args.ass).resolve() if args.ass else None,
        sample_audio=bool(args.sample_audio),
        target_lufs=float(args.target_lufs),
        lufs_tol=float(args.lufs_tol),
        max_tp_dbfs=float(args.max_tp_dbfs),
    )
    out_json = Path(args.output).resolve() if args.output else (Path(args.out_dir).resolve() / "qa_report.json")
    write_json(out_json, report)
    print(f"QA report saved: {out_json} (ok={report['ok']})")
    return 0 if report["ok"] else 1


def main() -> None:
    parser = argparse.ArgumentParser(prog="drama-recap-tools", description="Toolkit for cinematic drama recap production.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_env = sub.add_parser("check-env", help="Verify FFmpeg, Python deps, fonts, Whisper, and API key status.")
    p_env.add_argument("--output", help="Write JSON report to file.")
    p_env.set_defaults(func=cmd_check_env)

    p_init = sub.add_parser("init-project", help="Create a standard 5-folder episode workspace.")
    p_init.add_argument("--dir", required=True, help="Target project directory.")
    p_init.add_argument("--preset", default="cinema_mystery_235", help="Built-in preset name or JSON file path.")
    p_init.add_argument("--force", action="store_true", help="Overwrite existing episode_manifest.json.")
    p_init.add_argument("--output", help="Write summary JSON to file.")
    p_init.set_defaults(func=cmd_init_project)

    p_probe = sub.add_parser("probe-video", help="Inspect source video and generate subtitle mask guides + 16-frame overview.")
    p_probe.add_argument("--video", required=True, help="Source video path.")
    p_probe.add_argument("--out-dir", required=True, help="Directory to save contact sheets & report.")
    p_probe.add_argument("--flip180", action="store_true", help="Rotate 180 deg before generating guides.")
    p_probe.add_argument("--sample-times", help="Comma-separated seconds for mask_guides.jpg (4 points recommended).")
    p_probe.add_argument("--output", help="Override JSON report path.")
    p_probe.set_defaults(func=cmd_probe_video)

    p_pin = sub.add_parser("pin-orig", help="Pin word-level original dialogue timestamps using local Whisper.")
    p_pin.add_argument("--video", required=True, help="Source video path.")
    p_pin.add_argument("--ranges", required=True, help="JSON list of {name, start, end} ranges.")
    p_pin.add_argument("--language", default="ko", help="Source dialogue language code (e.g. ko, ja, zh).")
    p_pin.add_argument("--model", default="large-v3-turbo", help="Whisper model name.")
    p_pin.add_argument("--output", required=True, help="Output JSON path.")
    p_pin.set_defaults(func=cmd_pin_orig)

    p_qa = sub.add_parser("qa", help="Validate rendered MP4, ebur128 loudness, subtitles, and generate QA grids.")
    p_qa.add_argument("--video", required=True, help="Rendered MP4 path.")
    p_qa.add_argument("--srt", required=True, help="Review/secondary SRT path.")
    p_qa.add_argument("--ass", help="Optional burned-in ASS file to check cue count parity.")
    p_qa.add_argument("--out-dir", required=True, help="Directory to write QA grids & report.")
    p_qa.add_argument("--sample-audio", action="store_true", help="Extract lightweight MP3 listening slices.")
    p_qa.add_argument("--target-lufs", type=float, default=-14.0)
    p_qa.add_argument("--lufs-tol", type=float, default=0.8)
    p_qa.add_argument("--max-tp-dbfs", type=float, default=-1.0)
    p_qa.add_argument("--output", help="Override JSON report path.")
    p_qa.set_defaults(func=cmd_qa)

    args = parser.parse_args()
    sys.exit(args.func(args))


if __name__ == "__main__":
    main()
