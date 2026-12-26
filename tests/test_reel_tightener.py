import json
import subprocess

import pytest

import reel_tightener as rt


def w(word, start, end):
    return {"word": word, "start": start, "end": end}


def test_um_is_only_a_filler_in_english():
    words = [w("Um,", 0, .2), w("drei", .3, .5)]
    assert [x["word"] for x in rt.remove_fillers(words, "en")] == ["drei"]
    assert len(rt.remove_fillers(words, "de")) == 2


def test_long_pause_is_cut_and_short_pause_stays():
    assert len(rt.keep_parts([w("a", 0, 1), w("b", 1.2, 2.2)], 5)) == 1
    parts = rt.keep_parts([w("a", 0, 1), w("b", 3, 4)], 5)
    assert len(parts) == 2 and sum(b - a for a, b in parts) < 2.5


def test_no_words_keeps_whole_video():
    assert rt.keep_parts([], 5) == [(0.0, 5)]


def test_words_move_to_new_timeline():
    words = [w("a", 0, 1), w("b", 3, 4)]
    new = rt.remap_words(words, rt.keep_parts(words, 5))
    assert new[1]["start"] == pytest.approx(1.133, abs=.05)


def test_timestamp_rounds_over_the_minute():
    assert rt._ts(59.999) == "0:01:00.00"


def test_caption_text_cannot_inject_ass_tags():
    assert "{\\b1}" not in rt.build_ass([w("{\\b1}x", 0, 1)], 1)


def test_bad_color():
    with pytest.raises(rt.ReelError):
        rt.build_ass([], 1, color="blue")


@pytest.mark.parametrize("size,audio,layout", [("640x360", True, "blur"), ("640x360", True, "crop"), ("360x640", False, "blur")])
def test_export(tmp_path, size, audio, layout):
    src, out = tmp_path / "it's a, test.mp4", tmp_path / "out.mp4"
    cmd = ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"testsrc2=s={size}:r=25:d=6"]
    if audio:
        cmd += ["-f", "lavfi", "-i", "sine=d=6"]
    subprocess.run(cmd + ["-c:v", "libx264", "-pix_fmt", "yuv420p", str(src)], check=True)
    report = rt.make_reel(src, out, words=[w("one", .5, 1.5), w("two", 3, 4), w("three", 5, 5.9)], language="en", layout=layout)
    d = json.loads(subprocess.run(["ffprobe", "-v", "error", "-of", "json", "-show_streams", str(out)], capture_output=True, check=True).stdout)
    v = next(s for s in d["streams"] if s["codec_type"] == "video")
    assert (v["width"], v["height"], v["r_frame_rate"], v["codec_name"], v["profile"]) == (1080, 1920, "30/1", "h264", "High")
    assert float(v["duration"]) == pytest.approx(report["after"], abs=.05)
    sound = [s for s in d["streams"] if s["codec_type"] == "audio"]
    assert bool(sound) == audio
    if audio:
        assert float(sound[0]["duration"]) == pytest.approx(float(v["duration"]), abs=.1)
