# reel-tightener

Turns a talking video into a tight vertical reel for TikTok, Instagram or YouTube Shorts.

- cuts pauses and filler words (English and German)
- adds word-by-word captions and highlights the spoken word
- exports 1080x1920, 30 fps, H.264 High, about 16 Mbit/s, with sound at around -14 LUFS
- runs on your own computer, no API key and no upload

This is an early version. It grew out of the clip cutter I'm building for my own platform, VOXYR.

## Install

You need Python 3.10+ and [FFmpeg](https://ffmpeg.org) with libass.

```
pip install git+https://github.com/Devin19999999/reel-tightener
```

The captions use the free font [Anton](https://fonts.google.com/specimen/Anton). If it is not installed, FFmpeg uses another font.

## Use

```
reel-tightener talk.mp4
reel-tightener talk.mp4 reel.mp4 --language de --model medium
reel-tightener talk.mp4 --layout crop --color "#ffd400"
```

The first run downloads the Whisper speech model. After that it works offline.

| Option | What it does |
| --- | --- |
| `--language` | Language of the speech, for example `en` or `de` (default: detect) |
| `--model` | Whisper model: `tiny`, `base`, `small`, `medium`, `large-v3` |
| `--max-gap` | Cut pauses longer than this many seconds (default: 0.35) |
| `--layout` | Landscape video: `blur` shows the whole picture, `crop` cuts out the centre |
| `--font`, `--color` | Caption font and colour of the spoken word |
| `--no-captions`, `--no-zoom`, `--keep-fillers` | Switch a step off |

## Limits

- Whisper often leaves out filler words by itself. Those are only cut if they sit inside a pause.
- `crop` always uses the centre. It does not follow faces.
- Captions are made for languages that put spaces between words.

## Tests

```
pip install pytest
pytest
```

## License

MIT, see [LICENSE](LICENSE). Third-party code: [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
