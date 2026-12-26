"""reel-tightener: turn a talking video into a tight vertical reel.

Removes pauses and filler words, adds word-by-word captions and exports 1080x1920 at 30 fps.
Runs locally with FFmpeg and faster-whisper. No API key needed.

The caption layout in build_ass() is adapted from gtavi-claudecode (MIT), see THIRD_PARTY_NOTICES.md.
"""
import argparse
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

__version__ = "0.1.0"

W, H, FPS = 1080, 1920, 30
MAX_GAP = 0.35   # pauses longer than this are cut (seconds)
PAD = 0.07       # air around every spoken part, so words are not clipped
MIN_PART = 0.6   # shorter parts are joined to the previous one
ZOOM = 1.14      # punch-in factor

# Fillers depend on the language: "um" is a filler in English but a normal word in German.
FILLERS = {
    "en": {"uh", "uhm", "um", "hm", "hmm", "mhm", "erm"},
    "de": {"äh", "ähm", "öh", "öhm", "ehm", "hm", "hmm", "mhm"},
}
VIDEO_EXPORT = ["-r", str(FPS), "-c:v", "libx264", "-profile:v", "high", "-pix_fmt", "yuv420p",
                "-b:v", "16M", "-maxrate", "20M", "-bufsize", "32M"]
AUDIO_EXPORT = ["-c:a", "aac", "-b:a", "192k", "-ar", "48000"]


class ReelError(Exception):
    """A problem the user can fix."""


def run(cmd, **kw):
    try:
        return subprocess.run([str(c) for c in cmd], check=True, capture_output=True, **kw)
    except FileNotFoundError:
        raise ReelError(f"{cmd[0]} was not found. Please install FFmpeg.") from None
    except subprocess.CalledProcessError as e:
        raise ReelError(f"{cmd[0]} failed: {e.stderr.decode(errors='replace').strip()[-600:]}") from None


def probe(path):
    """Duration, displayed size and whether there is an audio track."""
    out = json.loads(run(["ffprobe", "-v", "error", "-print_format", "json", "-show_streams", "-show_format", path]).stdout)
    video = next((s for s in out["streams"] if s.get("codec_type") == "video"), None)
    if not video:
        raise ReelError("The file has no video track.")
    w, h = int(video["width"]), int(video["height"])
    # Phones store portrait video sideways plus a rotation hint.
    turns = [(video.get("tags") or {}).get("rotate", 0)]
    turns += [d.get("rotation", 0) for d in video.get("side_data_list") or []]
    if any(abs(int(float(t or 0))) % 180 == 90 for t in turns):
        w, h = h, w
    return {"duration": float(out["format"]["duration"]), "width": w, "height": h,
            "audio": any(s.get("codec_type") == "audio" for s in out["streams"])}


def transcribe(path, model="small", language=None):
    """Return (words, language). A word is {"start", "end", "word"} in seconds."""
    try:
        import numpy as np
        from faster_whisper import WhisperModel
    except ImportError:
        raise ReelError("faster-whisper is missing. Install it with: pip install faster-whisper") from None
    # Decode with FFmpeg: the decoder built into faster-whisper breaks with some PyAV versions.
    raw = run(["ffmpeg", "-v", "error", "-i", path, "-map", "0:a:0", "-af", "aresample=async=1:first_pts=0",
               "-ac", "1", "-ar", "16000", "-f", "f32le", "-"]).stdout
    whisper = WhisperModel(model, device="cpu", compute_type="int8")
    segments, info = whisper.transcribe(np.frombuffer(raw, np.float32), language=language, word_timestamps=True, vad_filter=True,
                                        condition_on_previous_text=False)
    words = [{"start": float(w.start), "end": float(w.end), "word": w.word.strip()}
             for s in segments for w in (s.words or []) if w.word.strip()]
    return words, info.language


def remove_fillers(words, language):
    fillers = FILLERS.get(language, set())
    return [w for w in words if re.sub(r"\W", "", w["word"].lower()) not in fillers]


def _frame(t):
    return round(t * FPS) / FPS


def keep_parts(words, duration, max_gap=MAX_GAP):
    """Spoken parts [(start, end)], aligned to frames so picture and sound stay in sync."""
    if not words:
        return [(0.0, duration)]
    parts = []
    for w in words:
        a, b = max(0.0, w["start"] - PAD), min(duration, w["end"] + PAD)
        if parts and (a - parts[-1][1] <= max_gap):
            parts[-1][1] = max(parts[-1][1], b)
        else:
            parts.append([a, b])
    merged = []
    for a, b in parts:
        if merged and b - a < MIN_PART and a - merged[-1][1] < 1.0:
            merged[-1][1] = b
        else:
            merged.append([a, b])
    return [(_frame(a), _frame(b)) for a, b in merged if _frame(b) > _frame(a)]


def remap_words(words, parts):
    """Move word times onto the shortened timeline."""
    out, offset = [], 0.0
    for a, b in parts:
        for w in words:
            if a <= w["start"] < b:
                out.append({**w, "start": round(w["start"] - a + offset, 3), "end": round(min(w["end"], b) - a + offset, 3)})
        offset += b - a
    return out


def _ts(t):
    cs = max(0, round(t * 100))
    return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def _escape(text):
    return text.replace("\\", "").replace("{", "(").replace("}", ")").replace("\n", " ")


def _ass_color(rgb):
    if not re.fullmatch(r"#?[0-9a-fA-F]{6}", rgb):
        raise ReelError("The colour must look like #9fd4ff.")
    rgb = rgb.lstrip("#").upper()
    return f"&H00{rgb[4:6]}{rgb[2:4]}{rgb[0:2]}&"


def build_ass(words, duration, font="Anton", color="#9fd4ff"):
    """ASS subtitles: up to three words at a time, the spoken one is highlighted."""
    highlight = _ass_color(color)
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 0

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,{font.replace(",", "")},96,&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,0,0,0,0,100,100,1,0,1,7,3,5,60,60,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    groups, current = [], []
    for w in words:
        if current and (len(current) == 3 or w["start"] - current[-1]["end"] > 0.6 or current[-1]["word"][-1:] in ".?!,"):
            groups.append(current)
            current = []
        current.append(w)
    if current:
        groups.append(current)
    lines = []
    for i, group in enumerate(groups):
        following = groups[i + 1][0]["start"] if i + 1 < len(groups) else duration
        group_end = min(following, group[-1]["end"] + 0.4, duration)
        for k, w in enumerate(group):
            a, b = w["start"], group[k + 1]["start"] if k + 1 < len(group) else group_end
            if b <= a:
                continue
            text = " ".join("{\\c" + highlight + "}" + _escape(x["word"].upper()) + "{\\c&H00FFFFFF&}" if j == k
                            else _escape(x["word"].upper()) for j, x in enumerate(group))
            pop = "{\\fscx112\\fscy112\\t(0,90,\\fscx100\\fscy100)}" if k == 0 else ""
            lines.append(f"Dialogue: 0,{_ts(a)},{_ts(b)},Cap,,0,0,0,,{{\\pos({W // 2},1380)}}{pop}{text}")
    return header + "\n".join(lines) + "\n"


def frame_filter(info, layout, zoom=False):
    """FFmpeg filter that turns any picture into 1080x1920."""
    fill = f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H}"
    if layout == "blur" and info["width"] / info["height"] > W / H + 0.01:
        vf = f"split[a][b];[a]{fill},boxblur=28:2,eq=brightness=-0.12[bg];[b]scale={W}:-2[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2"
    else:
        vf = fill
    if zoom:
        vf += f",scale={int(W * ZOOM) // 2 * 2}:{int(H * ZOOM) // 2 * 2},crop={W}:{H}"
    return vf + f",setsar=1,fps={FPS},format=yuv420p"


def render(path, out_path, words, info, *, parts, captions=True, layout="blur", zoom=True, font="Anton", color="#9fd4ff"):
    path, out_path = Path(path).resolve(), Path(out_path).resolve()
    if path == out_path:
        raise ReelError("Input and output must be different files.")
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        for i, (a, b) in enumerate(parts):
            frames = max(1, round((b - a) * FPS))
            punch = zoom and i % 2 == 1 and (layout == "crop" or info["height"] > info["width"])
            cmd = ["ffmpeg", "-v", "error", "-y", "-ss", f"{a:.4f}", "-i", path, "-filter_complex",
                   f"[0:v:0]{frame_filter(info, layout, punch)},tpad=stop_mode=clone:stop_duration=1[v]", "-map", "[v]",
                   "-frames:v", frames, "-c:v", "libx264", "-preset", "veryfast", "-crf", "16"]
            if info["audio"]:  # PCM between the steps: AAC would add a small gap at every cut
                cmd += ["-map", "0:a:0", "-af", f"aresample=48000,apad,atrim=end_sample={frames * 48000 // FPS}",
                        "-c:a", "pcm_s16le", "-ac", "2"]
            run(cmd + [tmp / f"p{i:04d}.mkv"])
        (tmp / "list.txt").write_text("".join(f"file 'p{i:04d}.mkv'\n" for i in range(len(parts))))
        vf = f"setpts=N/({FPS}*TB)"
        if captions and words:
            total = sum(b - a for a, b in parts)
            (tmp / "captions.ass").write_text(build_ass(remap_words(words, parts), total, font, color), encoding="utf-8")
            vf += ",ass=captions.ass"
        cmd = ["ffmpeg", "-v", "error", "-y", "-f", "concat", "-i", "list.txt", "-vf", vf]
        cmd += ["-af", "loudnorm=I=-14:TP=-1.5:LRA=11", *AUDIO_EXPORT] if info["audio"] else ["-an"]
        run(cmd + [*VIDEO_EXPORT, "-movflags", "+faststart", out_path], cwd=tmp)


def make_reel(path, out_path, *, words=None, language=None, model="small", max_gap=MAX_GAP, keep_fillers=False, **options):
    """Do everything. Returns a small report."""
    if not Path(path).is_file():
        raise ReelError(f"File not found: {path}")
    info = probe(path)
    if words is None:
        words, language = transcribe(path, model, language) if info["audio"] else ([], language)
    spoken = words if keep_fillers else remove_fillers(words, language)
    parts = keep_parts(spoken, info["duration"], max_gap)
    render(path, out_path, spoken, info, parts=parts, **options)
    return {"language": language, "before": round(info["duration"], 2), "after": round(sum(b - a for a, b in parts), 2),
            "parts": len(parts), "fillers_removed": len(words) - len(spoken)}


def main(argv=None):
    p = argparse.ArgumentParser(prog="reel-tightener", description="Cut pauses and fillers, add word captions, export a vertical reel.")
    p.add_argument("input")
    p.add_argument("output", nargs="?", help="default: <input>_reel.mp4")
    p.add_argument("--language", help="for example en or de (default: detect)")
    p.add_argument("--model", default="small", help="Whisper model: tiny, base, small, medium, large-v3")
    p.add_argument("--max-gap", type=float, default=MAX_GAP, help="cut pauses longer than this many seconds (default: %(default)s)")
    p.add_argument("--layout", choices=["blur", "crop"], default="blur", help="landscape video: blurred background or centre crop")
    p.add_argument("--font", default="Anton", help="installed font for the captions")
    p.add_argument("--color", default="#9fd4ff", help="colour of the spoken word")
    p.add_argument("--no-captions", action="store_true")
    p.add_argument("--no-zoom", action="store_true")
    p.add_argument("--keep-fillers", action="store_true")
    p.add_argument("--version", action="version", version=__version__)
    a = p.parse_args(argv)
    out = a.output or str(Path(a.input).with_name(Path(a.input).stem + "_reel.mp4"))
    try:
        r = make_reel(a.input, out, language=a.language, model=a.model, max_gap=a.max_gap, keep_fillers=a.keep_fillers,
                      captions=not a.no_captions, layout=a.layout, zoom=not a.no_zoom, font=a.font, color=a.color)
    except ReelError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    print(f"{out}: {r['before']} s -> {r['after']} s, {r['parts']} parts, {r['fillers_removed']} fillers removed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
