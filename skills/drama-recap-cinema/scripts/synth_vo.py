#!/usr/bin/env python3
"""
CLI (`drama-recap-vo`): Batch ElevenLabs `/with-timestamps` synthesis for drama-recap-cinema.
Features:
  - Resumable cache (skips non-empty existing .mp3 + _align.json)
  - Monotonic-clock rate limiting + exponential backoff on 5xx/timeouts
  - Explicit RateLimitError on HTTP 429; full response body reported on 4xx
  - Validates every subtitle clause `needle` matches synthesized text exactly
  - Prints VO / Original dialogue / breath duration breakdown
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

try:
    from .common import load_preset, resolve_project_root, write_json
except ImportError:
    from common import load_preset, resolve_project_root, write_json  # type: ignore


class RateLimitError(RuntimeError):
    """Raised when ElevenLabs returns HTTP 429 Too Many Requests."""


def _synth_block(
    api_key: str,
    voice_id: str,
    model_id: str,
    voice_settings: dict[str, Any],
    text: str,
    rate_limit_s: float,
    last_req_ts: list[float],
    max_retries: int = 3,
) -> tuple[bytes, dict[str, Any]]:
    url = f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}/with-timestamps"
    payload = json.dumps({
        "text": text,
        "model_id": model_id,
        "voice_settings": voice_settings,
    }).encode("utf-8")

    for attempt in range(1, max_retries + 1):
        elapsed = time.monotonic() - last_req_ts[0]
        if elapsed < rate_limit_s:
            time.sleep(rate_limit_s - elapsed)
        last_req_ts[0] = time.monotonic()

        req = urllib.request.Request(
            url,
            data=payload,
            headers={"xi-api-key": api_key, "Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            audio_bytes = base64.b64decode(data["audio_base64"])
            align = data.get("alignment", {})
            return audio_bytes, align
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="ignore")[:800]
            if exc.code == 429:
                raise RateLimitError(
                    f"HTTP 429 Rate Limit from {url} (min_interval={rate_limit_s}s): {body}"
                ) from exc
            if 500 <= exc.code < 600 and attempt < max_retries:
                wait = 2.0 ** attempt
                print(f"[retry {attempt}/{max_retries}] HTTP {exc.code}, sleeping {wait:.1f}s...", file=sys.stderr)
                time.sleep(wait)
                continue
            raise RuntimeError(f"HTTP {exc.code} from {url}: {body}") from exc
        except (urllib.error.URLError, TimeoutError) as exc:
            if attempt < max_retries:
                wait = 2.0 ** attempt
                print(f"[retry {attempt}/{max_retries}] Network error ({exc}), sleeping {wait:.1f}s...", file=sys.stderr)
                time.sleep(wait)
                continue
            raise RuntimeError(f"Request failed after {max_retries} attempts for {url}: {exc}") from exc

    raise RuntimeError(f"Unexpected retry exhaustion for {url}")


def main() -> None:
    parser = argparse.ArgumentParser(prog="drama-recap-vo", description="Batch synthesize ElevenLabs VO with timestamps.")
    parser.add_argument("--manifest", required=True, help="Path to episode_manifest.json.")
    parser.add_argument("--preset", help="Override preset name or JSON file path.")
    parser.add_argument("--only-hook", action="store_true", help="Synthesize only acts flagged with is_hook=true.")
    parser.add_argument("--dry-run", action="store_true", help="Validate manifest text/needles without calling API.")
    parser.add_argument("--rate-limit", type=float, default=None, help="Minimum seconds between API calls.")
    parser.add_argument("--output", help="Optional JSON summary report path.")
    args = parser.parse_args()

    manifest_path = Path(args.manifest).resolve()
    if not manifest_path.exists():
        print(f"ERROR: manifest not found: {manifest_path}", file=sys.stderr)
        sys.exit(1)

    project_root = resolve_project_root(manifest_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    preset_ref = args.preset or manifest.get("preset", "cinema_mystery_235")
    preset = load_preset(preset_ref, manifest.get("preset_overrides"))
    voice_cfg = preset["voice"]

    vo_dir = project_root / "03_audio" / "vo_blocks"
    vo_dir.mkdir(parents=True, exist_ok=True)

    acts = [a for a in manifest["acts"] if (not args.only_hook or a.get("is_hook"))]
    if not acts:
        print("ERROR: no matching acts found (check is_hook flag when using --only-hook).", file=sys.stderr)
        sys.exit(1)

    api_key = os.environ.get("ELEVENLABS_API_KEY", "").strip()
    if not args.dry_run and not api_key:
        print("ERROR: ELEVENLABS_API_KEY environment variable is not set.", file=sys.stderr)
        sys.exit(1)

    rate_limit_s = float(args.rate_limit if args.rate_limit is not None else voice_cfg.get("rate_limit_s", 0.6))
    last_req_ts = [0.0]

    total_vo_s = 0.0
    total_orig_s = 0.0
    total_pad_s = 0.0
    synthesized = 0
    cached = 0
    blocks_summary: list[dict[str, Any]] = []

    try:
        for act in acts:
            for blk in act["blocks"]:
                if blk["type"] == "orig":
                    for c in blk.get("clips", []):
                        total_orig_s += float(c["src_end"]) - float(c["src_start"])
                    continue
                if blk["type"] != "vo":
                    continue

                bid = blk["id"]
                text = blk["text"]
                pos = 0
                for cl in blk.get("clauses", []):
                    needle = cl["needle"]
                    idx = text.find(needle, pos)
                    if idx < 0:
                        raise ValueError(f"[{bid}] clause needle not found in text from {pos}: {needle!r}")
                    pos = idx + len(needle)

                pre = float(blk.get("pre_pad", 0.30))
                post = float(blk.get("post_pad", 0.30))
                total_pad_s += pre + post

                if args.dry_run:
                    est_dur = max(1.0, len(text.split()) / 2.45)
                    total_vo_s += est_dur
                    blocks_summary.append({"id": bid, "status": "dry_run", "est_dur_s": round(est_dur, 2), "words": len(text.split())})
                    continue

                mp3_path = vo_dir / f"{bid}.mp3"
                align_path = vo_dir / f"{bid}_align.json"
                if mp3_path.exists() and mp3_path.stat().st_size > 1000 and align_path.exists() and align_path.stat().st_size > 100:
                    align = json.loads(align_path.read_text(encoding="utf-8"))
                    dur = float(align["character_end_times_seconds"][-1])
                    cached += 1
                    status = "cached"
                else:
                    audio_bytes, align = _synth_block(
                        api_key=api_key,
                        voice_id=voice_cfg["voice_id"],
                        model_id=voice_cfg["model_id"],
                        voice_settings=voice_cfg["voice_settings"],
                        text=text,
                        rate_limit_s=rate_limit_s,
                        last_req_ts=last_req_ts,
                    )
                    mp3_path.write_bytes(audio_bytes)
                    align_path.write_text(json.dumps(align, ensure_ascii=False, indent=2), encoding="utf-8")
                    dur = float(align["character_end_times_seconds"][-1])
                    synthesized += 1
                    status = "synthesized"

                # Double-check needles against actual returned alignment text
                ali_text = "".join(align["characters"])
                pos = 0
                for cl in blk.get("clauses", []):
                    idx = ali_text.find(cl["needle"], pos)
                    if idx < 0:
                        raise ValueError(f"[{bid}] needle mismatch in alignment characters: {cl['needle']!r}")
                    pos = idx + len(cl["needle"])

                total_vo_s += dur
                blocks_summary.append({"id": bid, "status": status, "dur_s": round(dur, 2), "chars": len(text)})
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)

    est_total = total_vo_s + total_orig_s + total_pad_s
    report = {
        "only_hook": bool(args.only_hook),
        "dry_run": bool(args.dry_run),
        "voice": voice_cfg.get("voice_name", voice_cfg["voice_id"]),
        "synthesized_count": synthesized,
        "cached_count": cached,
        "vo_total_s": round(total_vo_s, 2),
        "orig_total_s": round(total_orig_s, 2),
        "pad_total_s": round(total_pad_s, 2),
        "estimated_total_s": round(est_total, 2),
        "vo_ratio_pct": round(total_vo_s / max(0.01, est_total) * 100.0, 1),
        "orig_ratio_pct": round(total_orig_s / max(0.01, est_total) * 100.0, 1),
        "blocks": blocks_summary,
    }
    if args.output:
        write_json(Path(args.output).resolve(), report)
        print(f"VO report saved: {args.output}")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
