#!/usr/bin/env python3
r"""
clipper.py - turn a stream VOD into vertical (9:16) highlight clips.
Uses DeepSeek or a local Ollama model to pick moments.

SETUP (once, inside a fresh empty folder)
    python -m venv env
    env\Scripts\activate                 (Windows)   |   source env/bin/activate  (Mac/Linux)
    pip install -r requirements.txt
    pip install nvidia-cublas-cu12 nvidia-cudnn-cu12      (only for an NVIDIA GPU)
    FFmpeg is installed with winget if it is missing on Windows; otherwise put it on PATH.
    DeepSeek key: save DEEPSEEK_API_KEY=sk-... in .env or set it in your environment.

RUN
    python clipper.py "https://www.youtube.com/watch?v=VIDEO_ID"        (YouTube)
    python clipper.py "https://www.twitch.tv/videos/123456789"          (Twitch VOD)
    python clipper.py "https://clips.twitch.tv/ClipName"                (Twitch clip -> 1 captioned clip)
    python clipper.py "<url>" --game "GTA 6" --min-score 8
    python clipper.py "<url>" --cpu-limit 50
    python clipper.py "<url>" --cookies-from-browser firefox            (private / sub-only / bot check)
    python clipper.py my_stream.mp4
    python clipper.py my_stream.mp4 --provider ollama --model qwen3:8b

Each clip also gets a big HEADING with emojis at the top, written by the selected LLM after reading THAT clip's
transcript, so it is about what happens in the clip (needs:  pip install pillow). Check how it looks first:  python clipper.py --preview-heading "WAIT FOR IT \U0001F631"   -> heading_preview.png
Disable with --no-heading, change colour with --heading-color FF3B3B, or --heading-secs 4 to show it briefly.

Captions (big word-by-word subtitles with the spoken word highlighted) are burned in by default;
the default reaction style uses a red spoken word with a pop-in effect. Add --no-captions to skip them,
or pick --caption-style colorful|phrase-color|classic. For Hindi speech use e.g.  --lang hi --font "Nirmala UI".

The default --layout auto detects a persistent facecam, places it in the top 35% and crops gameplay
to fill the rest. If no facecam is found, gameplay fills the frame without a blurred background.
Landscape layouts trim the bottom 7% of the source to remove the embedded social-name footer.
Use --facecam-box X,Y,W,H to override detection (source-pixel coordinates).
Face detection uses OpenCV Zoo YuNet; its ONNX model and MIT license are in ./models/.

Everything is written to ./output/<video>/ and the script RESUMES if you run it again
(download, audio, transcript, LLM results and finished clips are all cached).
There is no cap on the number of clips: every moment scoring >= --min-score is cut.
"""
from __future__ import annotations

import argparse
import bisect
import getpass
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

# Quiet, harmless Hugging Face warnings on Windows (set before faster-whisper is imported).
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")

SR = 16_000          # sample rate Whisper expects
TRANSCRIBE_CHUNK_SEC = 300
TRANSCRIBE_OVERLAP_SEC = 5
WINDOW_SEC = 600     # transcript chunk sent to the LLM per request
OVERLAP_SEC = 45     # overlap between chunks so moments on a boundary aren't lost
SNAP_SEC = 6         # max shift when snapping a clip edge to a sentence boundary

GPU_ENC = ["-c:v", "h264_nvenc", "-preset", "p5", "-rc", "vbr", "-cq", "19", "-b:v", "0"]
CPU_ENC = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "18"]
FOOTER_CROP_RATIO = 0.07


# --------------------------------------------------------------------------- helpers
def log(msg: str = "") -> None:
    print(msg, flush=True)


def die(msg: str) -> None:
    print(f"\nERROR: {msg}", file=sys.stderr)
    sys.exit(1)


def slugify(text: str, limit: int = 40) -> str:
    s = re.sub(r"[^A-Za-z0-9]+", "_", text or "").strip("_")
    return s[:limit].strip("_") or "clip"


def stamp(sec: float) -> str:
    sec = int(sec)
    return f"{sec // 3600}h{sec % 3600 // 60:02d}m{sec % 60:02d}s"


def read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def write_json(path: Path, data, indent=None) -> None:
    tmp = path.with_name(path.name + ".part")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=indent), encoding="utf-8")
    os.replace(tmp, path)


def ffmpeg(args: list[str], cwd: Path | None = None) -> tuple[bool, str]:
    cmd = ["ffmpeg", "-y", "-nostdin", "-hide_banner", "-loglevel", "error", *args]
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                       cwd=str(cwd) if cwd else None)
    return r.returncode == 0, (r.stderr or "").strip()


def need_ffmpeg() -> None:
    missing = [tool for tool in ("ffmpeg", "ffprobe") if not shutil.which(tool)]
    if missing and os.name == "nt" and shutil.which("winget"):
        log("FFmpeg tools are missing; attempting installation with winget...")
        try:
            result = subprocess.run(
                ["winget", "install", "--id", "Gyan.FFmpeg", "-e",
                 "--accept-source-agreements", "--accept-package-agreements"],
                capture_output=True, text=True, encoding="utf-8", errors="replace")
            if result.returncode != 0:
                detail = (result.stderr or result.stdout).strip()
                if detail:
                    log(f"  winget: {detail[-1000:]}")
        except OSError as e:
            log(f"  winget could not be started: {e}")
        try:
            refresh_windows_path()
        except OSError as e:
            log(f"  Could not refresh the Windows PATH: {e}")

    for tool in ("ffmpeg", "ffprobe"):
        if not shutil.which(tool):
            die(f"'{tool}' was not found on PATH. Install FFmpeg "
                "(Windows: winget install Gyan.FFmpeg), then close and reopen your terminal.")


def refresh_windows_path() -> None:
    if os.name != "nt":
        return
    import winreg

    registry_paths = (
        (winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"),
        (winreg.HKEY_CURRENT_USER, "Environment"),
    )
    paths = []
    for hive, key_path in registry_paths:
        try:
            with winreg.OpenKey(hive, key_path) as key:
                value, _ = winreg.QueryValueEx(key, "Path")
        except FileNotFoundError:
            continue
        paths.append(os.path.expandvars(value))
    if paths:
        os.environ["PATH"] = os.pathsep.join([*paths, os.environ.get("PATH", "")])


def probe_duration(path: Path) -> float:
    r = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=nw=1:nk=1", str(path)],
        capture_output=True, text=True, errors="replace")
    try:
        return float(r.stdout.strip())
    except ValueError:
        return 0.0


def probe_size(path: Path) -> tuple[int, int]:
    r = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
         "stream=width,height", "-of", "csv=p=0", str(path)],
        capture_output=True, text=True, errors="replace")
    try:
        w, h = r.stdout.strip().split(",")[:2]
        return int(w), int(h)
    except ValueError:
        return 1280, 720


def parse_box(value: str) -> tuple[int, int, int, int]:
    try:
        x, y, width, height = (int(part) for part in value.split(","))
    except (ValueError, TypeError):
        raise argparse.ArgumentTypeError("facecam box must be x,y,width,height") from None
    if x < 0 or y < 0 or width <= 0 or height <= 0:
        raise argparse.ArgumentTypeError("facecam box coordinates must be non-negative and size positive")
    return x, y, width, height


def has_ass_filter() -> bool:
    r = subprocess.run(["ffmpeg", "-hide_banner", "-filters"], capture_output=True, text=True, errors="replace")
    return bool(re.search(r"\bass\b", r.stdout))


def check_nvenc() -> tuple[bool, str]:
    return ffmpeg(["-f", "lavfi", "-i", "color=c=black:s=256x256:d=0.1", "-frames:v", "1",
                   *GPU_ENC, "-f", "null", "-"])


def parse_cpu_limit(value: str) -> int:
    try:
        percent = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError("CPU limit must be an integer from 1 to 100") from None
    if not 1 <= percent <= 100:
        raise argparse.ArgumentTypeError("CPU limit must be an integer from 1 to 100")
    return percent


_CPU_LIMIT_JOB = None


def limit_process_cpu(percent: int) -> None:
    """Apply a Windows Job Object CPU cap to this process and its child processes."""
    global _CPU_LIMIT_JOB
    if os.name != "nt":
        die("--cpu-limit is currently supported only on Windows.")

    import ctypes
    from ctypes import wintypes

    class CpuRateControlInformation(ctypes.Structure):
        _fields_ = [("ControlFlags", wintypes.DWORD), ("CpuRate", wintypes.DWORD)]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    kernel32.SetInformationJobObject.argtypes = [
        wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
    ]
    kernel32.SetInformationJobObject.restype = wintypes.BOOL
    kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    kernel32.AssignProcessToJobObject.restype = wintypes.BOOL
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL

    job = kernel32.CreateJobObjectW(None, None)
    if not job:
        die(f"Could not create Windows CPU limit job: {ctypes.WinError(ctypes.get_last_error())}")

    settings = CpuRateControlInformation()
    settings.ControlFlags = 0x1 | 0x4  # enable CPU rate control and enforce a hard cap
    settings.CpuRate = percent * 100
    if not kernel32.SetInformationJobObject(
            job, 15, ctypes.byref(settings), ctypes.sizeof(settings)):
        error = ctypes.WinError(ctypes.get_last_error())
        kernel32.CloseHandle(job)
        die(f"Could not configure Windows CPU limit: {error}")

    if not kernel32.AssignProcessToJobObject(job, kernel32.GetCurrentProcess()):
        error = ctypes.WinError(ctypes.get_last_error())
        kernel32.CloseHandle(job)
        die(f"Could not apply Windows CPU limit: {error}")

    _CPU_LIMIT_JOB = job
    log(f"Limiting this process and its child processes to {percent}% of total CPU capacity.")


# --------------------------------------------------------------------------- 1. video
URL_HINT = re.compile(r"^(?:www\.|m\.|go\.)?(?:youtube\.com|youtu\.be|twitch\.tv|clips\.twitch\.tv)/", re.I)
LOGIN_HINT = re.compile(r"sign in|log ?in|bot|private|subscriber|members|age|cookies", re.I)


def normalize_url(source: str) -> str:
    """Accept links pasted without https:// (e.g. twitch.tv/videos/123)."""
    s = source.strip().strip("\"'")
    return "https://" + s if URL_HINT.match(s) else s


def platform_of(info: dict) -> str:
    key = (info.get("extractor_key") or info.get("extractor") or "video").lower()
    for name in ("twitch", "youtube", "kick"):
        if name in key:
            return name
    return slugify(key, 15).lower()


def pick_format(platform: str, h: int) -> str:
    if platform == "twitch":  # Twitch streams are single files that already contain audio + video
        return f"b[height<={h}]/b"
    return (f"bv*[height<={h}][vcodec^=avc1]+ba[ext=m4a]/bv*[height<={h}][vcodec^=avc1]+ba"
            f"/b[height<={h}][ext=mp4]/bv*[height<={h}]+ba/b")


def get_video(source: str, out_root: Path, height: int, cookies_browser: str | None = None
              ) -> tuple[Path, Path, str]:
    """Return (video_file, work_dir, title). Downloads when `source` is a YouTube/Twitch/... link."""
    local = Path(source).expanduser()
    if local.is_file():
        work = out_root / slugify(local.stem)
        work.mkdir(parents=True, exist_ok=True)
        return local.resolve(), work, local.stem

    source = normalize_url(source)
    if not re.match(r"^https?://", source):
        die(f"'{source}' is neither an existing file nor an http(s) link.")
    try:
        import yt_dlp
    except ImportError:
        die("yt-dlp is not installed.  Run:  pip install yt-dlp")

    base = {"noplaylist": True}
    if cookies_browser:
        base["cookiesfrombrowser"] = (cookies_browser,)
    cookie_tip = "\nTip: for private / subscriber-only / bot-checked videos add  --cookies-from-browser firefox"

    with yt_dlp.YoutubeDL({**base, "quiet": True, "no_warnings": True}) as ydl:
        try:
            info = ydl.extract_info(source, download=False)
        except Exception as e:  # noqa: BLE001 - yt-dlp raises many types
            msg = str(e)
            die(f"Could not read that link: {msg}\nTip: pip install -U yt-dlp"
                + (cookie_tip if LOGIN_HINT.search(msg) else ""))

    platform = platform_of(info)
    title = info.get("title") or "video"
    if info.get("_type") == "playlist":
        if platform == "twitch":
            die("That is a Twitch channel / collection page. Open ONE video and copy its link "
                "(it looks like twitch.tv/videos/123456789).")
        die("That link is a playlist. Give a link to one single video.")
    if info.get("is_live"):
        if platform == "twitch":
            die("That Twitch channel is live right now. After the stream ends, open the channel's "
                "'Videos' tab and use the VOD link (twitch.tv/videos/...). The streamer must have "
                "past broadcasts enabled.")
        die("That stream is live right now. Run again with the VOD link after it ends.")
    log(f"Detected: {platform} - {title}")

    work = out_root / f"{platform}_{slugify(title, 30)}_{info.get('id', 'video')}"
    work.mkdir(parents=True, exist_ok=True)
    video = work / "video.mp4"
    if video.is_file() and video.stat().st_size > 1_000_000:
        log(f"Video already downloaded: {video}")
        return video, work, title

    opts = {**base, "format": pick_format(platform, height), "merge_output_format": "mp4",
            "outtmpl": str(work / "video.%(ext)s"), "retries": 10, "fragment_retries": 10,
            "concurrent_fragment_downloads": 4}
    log(f"Downloading ({height}p max)...")
    with yt_dlp.YoutubeDL(opts) as ydl:
        try:
            ydl.download([source])
        except Exception as e:  # noqa: BLE001
            msg = str(e)
            die(f"Download failed: {msg}\nTip: pip install -U yt-dlp, then run the same command again."
                + (cookie_tip if LOGIN_HINT.search(msg) else ""))

    if not video.is_file():  # merge ended up in another container
        found = [p for p in work.glob("video.*")
                 if p.suffix.lower() in {".mp4", ".mkv", ".webm"} and ".f" not in p.stem]
        if not found:
            die("Download finished but no merged video file was found in " + str(work))
        video = max(found, key=lambda p: p.stat().st_size)
    return video, work, title


# --------------------------------------------------------------------------- 2. transcript
def load_audio(video: Path, work: Path):
    """Decode audio with FFmpeg to a cached float32 mono 16 kHz file."""
    raw = work / "audio_16k.f32"
    if not raw.is_file() or raw.stat().st_size == 0:
        log("Extracting audio...")
        tmp = raw.with_name(raw.name + ".part")
        ok, err = ffmpeg(["-i", str(video), "-vn", "-ac", "1", "-ar", str(SR), "-f", "f32le", str(tmp)])
        if not ok:
            die("Could not extract audio (does the video have a sound track?)\n" + err[-500:])
        os.replace(tmp, raw)
    return raw


def register_cuda_dlls() -> None:
    """Windows: make pip-installed NVIDIA libraries (cuBLAS/cuDNN) visible to CTranslate2."""
    if os.name != "nt":
        return
    for base in map(Path, sys.path):
        nv = base / "nvidia"
        if not nv.is_dir():
            continue
        for b in nv.glob("*/bin"):
            try:
                os.add_dll_directory(str(b))
            except OSError:
                pass
            os.environ["PATH"] = str(b) + os.pathsep + os.environ.get("PATH", "")


def transcribe(audio, args, work: Path, required: bool = True) -> list[dict]:
    cache = work / "transcript.json"
    meta = {"model": args.whisper, "lang": args.lang or "auto", "words": True,
            "chunk_sec": TRANSCRIBE_CHUNK_SEC, "overlap_sec": TRANSCRIBE_OVERLAP_SEC}
    if not args.force:
        data = read_json(cache)
        if data and data.get("meta") == meta and data.get("segments"):
            log(f"Using cached transcript ({len(data['segments'])} segments).")
            return data["segments"]

    try:
        register_cuda_dlls()
        from faster_whisper import WhisperModel
    except ImportError:
        die("faster-whisper is not installed.  Run:  pip install faster-whisper")

    total_samples = audio.stat().st_size // 4
    total = total_samples / SR

    def run(device: str, ctype: str) -> list[dict]:
        import numpy as np

        log(f"Loading Whisper '{args.whisper}' on {device} ({ctype})...")
        model = WhisperModel(args.whisper, device=device, compute_type=ctype)
        samples = np.memmap(audio, dtype=np.float32, mode="r")
        chunk_samples = TRANSCRIBE_CHUNK_SEC * SR
        overlap_samples = TRANSCRIBE_OVERLAP_SEC * SR
        segs, t0 = [], time.time()
        for core_start in range(0, total_samples, chunk_samples):
            core_end = min(core_start + chunk_samples, total_samples)
            input_start = max(0, core_start - overlap_samples)
            input_end = min(total_samples, core_end + overlap_samples)
            gen, _info = model.transcribe(
                samples[input_start:input_end], language=args.lang, vad_filter=True,
                beam_size=1, condition_on_previous_text=False, word_timestamps=True)
            offset = input_start / SR
            core_start_sec, core_end_sec = core_start / SR, core_end / SR
            for s in gen:  # generator: the real work (and any GPU error) happens here
                start, end = s.start + offset, s.end + offset
                if not core_start_sec <= (start + end) / 2 < core_end_sec:
                    continue
                text = s.text.strip()
                if text:
                    words = [[round(w.start + offset, 2), round(w.end + offset, 2), w.word.strip()]
                             for w in (s.words or []) if w.word.strip()]
                    segs.append({"s": round(start, 2), "e": round(end, 2), "t": text, "w": words})
            pct = min(100.0, 100 * core_end / total) if total else 0
            print(f"\r  transcribing {pct:5.1f}%  ({time.time() - t0:.0f}s elapsed)", end="", flush=True)
        print()
        return segs

    segments = None
    for device, ctype in (("cuda", "int8_float16"), ("cpu", "int8")):
        try:
            segments = run(device, ctype)
            break
        except Exception as e:  # noqa: BLE001
            print()
            log(f"  {device} failed: {str(e)[:300]}")
            if device == "cuda":
                log("  Falling back to CPU - this is much slower for long streams.")
    if segments is None:
        die("Transcription failed on both GPU and CPU.")
    if not segments:
        if required:
            die("No speech was detected in this video, so nothing can be scored.")
        log("No speech detected - this clip will have no captions.")
        return []
    write_json(cache, {"meta": meta, "segments": segments})
    return segments


# --------------------------------------------------------------------------- 3. highlights
def system_prompt(args) -> str:
    return (
        f"You are a short-form video editor who finds viral clips in transcripts of {args.game} livestreams. "
        "Every input line looks like `[seconds] spoken text`. "
        "Reply with JSON only, in exactly this shape: "
        '{"clips":[{"start":<seconds>,"end":<seconds>,"score":<1-10>,'
        '"title":"<hook title, max 60 chars>","reason":"<one short sentence: what happens in the clip>"}]}. '
        f"Rules: each clip is {args.min_len}-{args.max_len} seconds long; start and end must be "
        "timestamps taken from the input; begin where the setup starts and end right after the payoff; "
        "the clip must make sense on its own; score = viral potential (10 = must post): funny reactions, "
        "rage, shocking or chaotic moments, big story beats, hot takes, memorable quotes; skip dead air, "
        "chatter about chat/donations/viewers, and repetitive talk; include EVERY moment that deserves "
        "6 or higher (there is no maximum) and return {\"clips\":[]} if there are none; "
        "clips must not overlap each other."
    )


def parse_clips(content: str) -> list[dict]:
    text = re.sub(r"^```(?:json)?|```$", "", (content or "").strip(), flags=re.M).strip()
    data = json.loads(text)
    items = data.get("clips", []) if isinstance(data, dict) else data
    out = []
    for c in items:
        try:
            out.append({"start": float(c["start"]), "end": float(c["end"]),
                        "score": float(c.get("score", 0)),
                        "title": str(c.get("title", "")).strip(),
                        "reason": str(c.get("reason", "")).strip()})
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
    return out


_CLIENT = None
OLLAMA_TIMEOUT_SECONDS = 600
OLLAMA_LOG_PATH = Path(__file__).resolve().parent / "ollama.log"


def log_ollama_event(message: str) -> None:
    timestamp = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    try:
        with OLLAMA_LOG_PATH.open("a", encoding="utf-8") as log_file:
            log_file.write(f"{timestamp} {message}\n")
    except OSError as error:
        log(f"Warning: could not write Ollama log {OLLAMA_LOG_PATH}: {error}")


def make_client(provider: str, ollama_url: str):
    global _CLIENT
    if _CLIENT is not None:
        return _CLIENT
    try:
        from openai import OpenAI
    except ImportError:
        die("The openai package is missing.  Run:  pip install openai")

    if provider == "ollama":
        key = "ollama"
        base_url = ollama_url.rstrip("/")
    else:
        key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
        if not key:
            key = getpass.getpass("Paste your DeepSeek API key (typing is hidden): ").strip()
        if not key:
            die("No DeepSeek API key provided.")
        base_url = "https://api.deepseek.com"

    timeout = OLLAMA_TIMEOUT_SECONDS if provider == "ollama" else 120
    _CLIENT = OpenAI(api_key=key, base_url=base_url, timeout=timeout, max_retries=0)
    return _CLIENT


def ask_llm(client, model: str, system: str, text: str, parse=parse_clips,
            temperature: float = 0.3, max_tokens: int = 3000, provider: str = "deepseek"):
    from openai import AuthenticationError
    last = None
    for attempt in range(4):
        started = time.monotonic()
        if provider == "ollama":
            log_ollama_event(
                f"request start model={model!r} attempt={attempt + 1}/4 "
                f"prompt_chars={len(system) + len(text)}"
            )
        try:
            r = client.chat.completions.create(
                model=model, temperature=temperature, max_tokens=max_tokens,
                response_format={"type": "json_object"},
                messages=[{"role": "system", "content": system}, {"role": "user", "content": text}])
            content = r.choices[0].message.content
            result = parse(content)
            if provider == "ollama":
                log_ollama_event(
                    f"request success model={model!r} attempt={attempt + 1}/4 "
                    f"elapsed_seconds={time.monotonic() - started:.1f} "
                    f"response_chars={len(content or '')}"
                )
            return result
        except AuthenticationError as e:
            if provider == "ollama":
                log_ollama_event(
                    f"request failed model={model!r} attempt={attempt + 1}/4 "
                    f"elapsed_seconds={time.monotonic() - started:.1f} "
                    f"error={type(e).__name__}: {str(e).replace(chr(10), ' ')[:1000]}"
                )
            if provider == "ollama":
                die("Ollama rejected the request. Check that the local Ollama server is running.")
            die("DeepSeek rejected the API key. Check it and run again.")
        except Exception as e:  # noqa: BLE001 - network, rate limit, bad JSON...
            last = e
            if provider == "ollama":
                log_ollama_event(
                    f"request failed model={model!r} attempt={attempt + 1}/4 "
                    f"elapsed_seconds={time.monotonic() - started:.1f} "
                    f"error={type(e).__name__}: {str(e).replace(chr(10), ' ')[:1000]}"
                )
            wait = 2 * 2 ** attempt
            log(f"    API problem ({type(e).__name__}); retrying in {wait}s")
            time.sleep(wait)
    raise RuntimeError(f"{provider.capitalize()} kept failing: {last}")


def build_windows(duration: float) -> list[tuple[float, float]]:
    wins, t = [], 0.0
    while t < duration:
        wins.append((t, min(t + WINDOW_SEC, duration)))
        if t + WINDOW_SEC >= duration:
            break
        t += WINDOW_SEC - OVERLAP_SEC
    return wins


def find_candidates(segments: list[dict], duration: float, args, work: Path) -> list[dict]:
    cache = work / "candidates.json"
    meta = {"game": args.game, "win": WINDOW_SEC, "ov": OVERLAP_SEC, "model": args.model,
            "min": args.min_len, "max": args.max_len, "schema": 2}
    if args.provider == "ollama":
        meta.update({"provider": args.provider, "endpoint": args.ollama_url.rstrip("/")})
    state = None if args.force else read_json(cache)
    if not state or state.get("meta") != meta:
        state = {"meta": meta, "windows": {}}

    wins = build_windows(duration)
    todo = [i for i in range(len(wins)) if str(i) not in state["windows"]]
    client, system = None, system_prompt(args)
    if todo:
        provider_name = "Ollama" if args.provider == "ollama" else "DeepSeek"
        log(f"Asking {provider_name} to find highlights ({len(todo)} of {len(wins)} transcript chunks)...")
    for i in todo:
        a, b = wins[i]
        lines = [f"[{int(s['s'])}] {s['t']}" for s in segments if a <= s["s"] < b]
        if len(lines) < 5:
            state["windows"][str(i)] = []
            continue
        client = client or make_client(args.provider, args.ollama_url)
        found = ask_llm(client, args.model, system, "\n".join(lines), provider=args.provider)
        state["windows"][str(i)] = found
        write_json(cache, state)  # save progress after every chunk
        log(f"  chunk {i + 1}/{len(wins)} ({stamp(a)}-{stamp(b)}): {len(found)} candidates")
    write_json(cache, state)
    return [c for v in state["windows"].values() for c in v]


def select_clips(cands: list[dict], segments: list[dict], duration: float, args) -> list[dict]:
    starts = [s["s"] for s in segments]
    ends = [s["e"] for s in segments]
    good, dropped = [], 0
    for c in cands:
        if c["score"] < args.min_score:
            continue
        a, b = max(0.0, c["start"]), min(duration, c["end"])
        if b <= a:
            dropped += 1
            continue
        i = bisect.bisect_right(starts, a) - 1          # snap start to a sentence start
        if i >= 0 and a - starts[i] <= SNAP_SEC:
            a = starts[i]
        j = bisect.bisect_left(ends, b)                 # snap end to a sentence end
        if j < len(ends) and ends[j] - b <= SNAP_SEC:
            b = ends[j]
        a, b = max(0.0, a - 1.0), min(duration, b + 1.0)  # small breathing room
        if not (args.min_len * 0.6 <= b - a <= args.max_len + 15):
            dropped += 1
            continue
        good.append({**c, "start": round(a, 2), "end": round(b, 2)})

    good.sort(key=lambda c: (-c["score"], c["start"]))   # best first, then remove overlaps
    kept = []
    for c in good:
        dur_c = c["end"] - c["start"]
        clash = False
        for k in kept:
            overlap = min(c["end"], k["end"]) - max(c["start"], k["start"])
            if overlap > 0.3 * min(dur_c, k["end"] - k["start"]):
                clash = True
                break
        if not clash:
            kept.append(c)
    kept.sort(key=lambda c: c["start"])
    if dropped:
        log(f"  ({dropped} candidates dropped: length out of range)")
    return kept


# --------------------------------------------------------------------------- 3b. clip-specific headings
# After the clips are chosen, the selected LLM reads each clip's own transcript and writes a heading about what
# actually happens in it. (One small request per clip; results are cached in headings_cache.json.)
GENERIC_RE = re.compile(
    r"^(WAIT FOR IT|WATCH THIS|WATCH TILL THE END|WAIT FOR THE END|NO WAY|OMG|INSANE( MOMENT)?|CRAZY( MOMENT)?"
    r"|UNBELIEVABLE|YOU WON'?T BELIEVE (THIS|IT)|THIS IS INSANE|EPIC MOMENT|FUNNY MOMENT|BEST MOMENT"
    r"|WHAT JUST HAPPENED|GTA ?6( MOMENT| CLIP| GAMEPLAY)?)$")


def heading_system_prompt(args) -> str:
    return (
        f"You write the on-screen hook heading for one short vertical {args.game} gaming clip. "
        "You get the clip's transcript as lines `[seconds] spoken text`, plus a little context from just "
        "before it (that context is NOT part of the clip). First work out what actually happens in the clip: "
        "who does what, what goes wrong or right, and how the streamer reacts. Then write ONE heading about that. "
        "Rules: 2-5 words, at most 28 letters (emojis do not count), ALL CAPS, English even if the speech is in "
        "another language. It must be specific to THIS clip: name the real event, object, person or reaction "
        "(good examples: DROVE OFF THE PIER, COPS CAUGHT HIM LYING, ROBBERY GONE WRONG). Do NOT use generic hooks "
        "such as WAIT FOR IT, WATCH THIS, NO WAY, INSANE, CRAZY MOMENT or YOU WON'T BELIEVE THIS. Make people "
        "curious without giving away the payoff. End with 1-2 emojis that match the subject or mood of this "
        "clip (for example a car, a laugh, a siren, a skull). No hashtags, no quotation marks. "
        'Reply with JSON only: {"heading":"<the heading>"}.'
    )


def clip_lines(segments: list[dict], start: float, end: float) -> str:
    return "\n".join(f"[{int(s['s'])}] {s['t']}" for s in segments if start <= s["s"] < end)


def parse_heading(content: str) -> str:
    text = re.sub(r"^```(?:json)?|```$", "", (content or "").strip(), flags=re.M).strip()
    data = json.loads(text)
    return str(data.get("heading", "") if isinstance(data, dict) else data).strip()


def is_generic(heading: str) -> bool:
    words = EMOJI_RE.sub("", heading).upper().strip(" !?.")
    return len(words.split()) < 2 or bool(GENERIC_RE.match(words))


def write_heading(client, args, system: str, c: dict, segments: list[dict]) -> str:
    """Heading for one clip, or '' if the model could only produce something generic."""
    body = clip_lines(segments, c["start"], c["end"])
    before = clip_lines(segments, max(0.0, c["start"] - 20), c["start"])
    parts = []
    if c.get("title"):
        parts.append(f"Working title (may be rough): {c['title']}")
    if c.get("reason"):
        parts.append(f"Why this moment was picked: {c['reason']}")
    if before:
        parts.append("CONTEXT JUST BEFORE THE CLIP (not part of it):\n" + before)
    parts.append("CLIP TRANSCRIPT:\n" + body)
    user = "\n\n".join(parts)

    heading = ""
    for attempt in range(2):
        text = user if attempt == 0 else (
            user + f"\n\nYour last heading ({heading!r}) was too generic. "
                   "Name the specific thing that happens in this clip.")
        heading = tidy_heading(ask_llm(client, args.model, system, text, parse=parse_heading,
                                       temperature=0.6, max_tokens=200, provider=args.provider), "")
        if heading and not is_generic(heading):
            return heading
    return ""


def assign_headings(clips: list[dict], segments: list[dict], work: Path, args) -> None:
    """Sets clip['heading'] for every clip. Clips without a transcript fall back to their title later."""
    for c in clips:
        c["heading"] = ""
    if not args.heading:
        return
    cache = work / "headings_cache.json"
    meta = {"game": args.game, "model": args.model, "v": 1}
    if args.provider == "ollama":
        meta.update({"provider": args.provider, "endpoint": args.ollama_url.rstrip("/")})
    state = None if args.force else read_json(cache)
    if not state or state.get("meta") != meta:
        state = {"meta": meta, "items": {}}

    todo = []
    for c in clips:
        key = f"{c['start']:.1f}-{c['end']:.1f}"
        if key in state["items"]:
            c["heading"] = state["items"][key]
        elif clip_lines(segments, c["start"], c["end"]):   # needs a transcript to understand the clip
            todo.append((key, c))
    if not todo:
        return

    log(f"\nWriting a specific heading for each clip ({len(todo)} to write)...")
    client, system = make_client(args.provider, args.ollama_url), heading_system_prompt(args)
    for n, (key, c) in enumerate(todo, 1):
        try:
            c["heading"] = write_heading(client, args, system, c, segments)
        except Exception as e:  # noqa: BLE001 - a failed heading must never stop the run
            log(f"  clip {n}/{len(todo)}: heading request failed ({str(e)[:120]}); using its title instead")
            continue
        if c["heading"]:
            state["items"][key] = c["heading"]
            write_json(cache, state)


# --------------------------------------------------------------------------- 4. captions
def clip_words(segments: list[dict], start: float, end: float) -> list[tuple[float, float, str]]:
    """Words that start inside [start, end], with times relative to the clip start."""
    words = []
    for s in segments:
        if s["e"] < start or s["s"] > end:
            continue
        ws = s.get("w")
        if not ws:  # no word timings (old cache): spread the words evenly across the segment
            toks = s["t"].split()
            if not toks:
                continue
            step = (s["e"] - s["s"]) / len(toks)
            ws = [[s["s"] + i * step, s["s"] + (i + 1) * step, t] for i, t in enumerate(toks)]
        for a, b, t in ws:
            if start - 0.05 <= a <= end:
                words.append((max(a, start) - start, min(b, end) - start, t))
    return words


def chunk_words(words, max_words: int = 3, max_chars: int = 16, gap: float = 0.6) -> list[list]:
    """Group words into short on-screen phrases (new phrase on pause, sentence end or length)."""
    chunks, cur = [], []
    for w in words:
        if cur:
            too_long = len(cur) >= max_words or len(" ".join(x[2] for x in cur + [w])) > max_chars
            if too_long or w[0] - cur[-1][1] > gap:
                chunks.append(cur)
                cur = []
        cur.append(w)
        if re.search(r"[.!?]$", w[2]):
            chunks.append(cur)
            cur = []
    if cur:
        chunks.append(cur)
    return chunks


def clean_word(t: str) -> str:
    t = re.sub(r"[{}\\]", "", t).strip()
    t = re.sub(r"[,.;:\"“”…]+$", "", t)
    return t.upper()


def ass_time(t: float) -> str:
    cs = int(round(max(0.0, t) * 100))
    h, cs = divmod(cs, 360000)
    m, cs = divmod(cs, 6000)
    s, cs = divmod(cs, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


# Accent colours in ASS order (BGR hex). Each phrase gets the next one in the list.
PALETTE = ["00FFFF", "952DFF", "FFE500", "00FF7C", "008AFF", "FF6BD6"]  # yellow, pink, cyan, green, orange, purple
POP_IN = "{\\fscx82\\fscy82\\t(0,130,\\fscx100\\fscy100)}"                # phrase grows 82% -> 100% in 0.13 s


def ctag(bgr: str) -> str:
    return "{\\c&H" + bgr + "&}"


def build_ass(words, width: int, height: int, font: str, style: str = "colorful") -> str:
    """ASS subtitle text, one phrase at a time with the spoken word highlighted.

    reaction     white text, spoken word red + pop-in
    classic      white text, spoken word yellow
    colorful     white text, spoken word in a NEW colour for every phrase + pop-in animation
    phrase-color whole phrase in its own colour (changes every phrase), spoken word white + pop-in
    """
    size = round(min(width, height) * 0.08)
    outline = max(2, round(size * 0.08))
    margin_ratio = 0.32 if style == "reaction" else (0.22 if height > width else 0.08)
    margin_v = round(height * margin_ratio)
    lines = [
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {width}", f"PlayResY: {height}",
        "WrapStyle: 0", "ScaledBorderAndShadow: yes", "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, "
        "Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        f"Style: Cap,{font},{size},&H00FFFFFF,&H000000FF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,"
        f"{outline},2,2,60,60,{margin_v},1",
        "", "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    chunks = chunk_words(words)
    for k, chunk in enumerate(chunks):
        next_start = chunks[k + 1][0][0] if k + 1 < len(chunks) else None
        pairs = [(w, clean_word(w[2])) for w in chunk]
        pairs = [(w, t) for w, t in pairs if t]
        accent = ("0000FF" if style == "reaction" else
                  "00FFFF" if style == "classic" else PALETTE[k % len(PALETTE)])
        base, active = ("FFFFFF", accent) if style != "phrase-color" else (accent, "FFFFFF")
        for i, (w, _) in enumerate(pairs):
            start = w[0]
            if i + 1 < len(pairs):
                end = pairs[i + 1][0][0]
            else:  # last word of the phrase: linger briefly, but never overlap the next phrase
                end = max(w[1], start + 0.15) + 0.2
                if next_start is not None:
                    end = min(end, next_start)
            end = max(end, start + 0.05)
            parts = [(ctag(active) + t + ctag(base)) if j == i else t for j, (_, t) in enumerate(pairs)]
            text = ctag(base) + " ".join(parts)
            if style != "classic" and i == 0:
                text = POP_IN + text
            lines.append(f"Dialogue: 0,{ass_time(start)},{ass_time(end)},Cap,,0,0,0,,{text}")
    return "\n".join(lines) + "\n"


# --------------------------------------------------------------------------- 4b. headings
# A big hook title with emojis is drawn into each clip. It is rendered to a PNG with Pillow (so the
# emojis keep their colours) and overlaid by FFmpeg.
EMOJI_RE = re.compile("([\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF\u2300-\u23FF\uFE0F\u200D]+)")

TEXT_FONT_PATHS = [
    r"C:\Windows\Fonts\impact.ttf", r"C:\Windows\Fonts\arialbd.ttf",
    "/System/Library/Fonts/Supplemental/Impact.ttf", "/Library/Fonts/Impact.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
]
# (path, native bitmap size or None for scalable fonts)
EMOJI_FONT_PATHS = [
    (r"C:\Windows\Fonts\seguiemj.ttf", None),
    ("/usr/share/fonts/truetype/noto/NotoColorEmoji.ttf", 109),
    ("/usr/share/fonts/noto/NotoColorEmoji.ttf", 109),
    ("/System/Library/Fonts/Apple Color Emoji.ttc", 160),
]


class EmojiUnavailable(Exception):
    pass


def fallback_heading(title: str) -> str:
    """No clip-specific heading available: use the first words of the clip's own title."""
    words = re.sub(r"[^A-Za-z0-9' ?!]", " ", title or "").split()[:4]
    return " ".join(words).upper()


def tidy_heading(heading: str, title: str = "") -> str:
    """Clean what the LLM returned: caps, no odd characters, short enough for 1-2 big lines."""
    h = re.sub(r"[\x00-\x1f<>{}\\]", " ", heading or "")
    h = re.sub(r"\s+", " ", h).strip().upper()
    if not EMOJI_RE.sub("", h).strip():
        h = fallback_heading(title)
    out, n = [], 0
    for tok in h.split(" "):
        k = len(EMOJI_RE.sub("", tok))
        if out and n + k + 1 > 30:
            break
        out.append(tok)
        n += k + 1
    res = " ".join(out)
    if not EMOJI_RE.search(res):
        m = EMOJI_RE.search(h)
        if m:
            res += " " + m.group(1)
    return res


class HeadingRenderer:
    def __init__(self, width: int, height: int, font_path: str | None = None, color: str = "FFE600"):
        from PIL import Image, ImageDraw, ImageFilter, ImageFont  # noqa: F401 - Pillow is optional
        self.W, self.H = width, height
        self.text_path = font_path if font_path and Path(font_path).is_file() else next(
            (p for p in TEXT_FONT_PATHS if Path(p).is_file()), None)
        self.emoji = next(((p, n) for p, n in EMOJI_FONT_PATHS if Path(p).is_file()), None)
        c = color.lstrip("#")
        self.color = tuple(int(c[i:i + 2], 16) for i in (0, 2, 4)) if re.fullmatch(r"[0-9a-fA-F]{6}", c) \
            else (255, 230, 0)
        self._fonts, self._runs = {}, {}

    # -- building blocks ------------------------------------------------------------------
    def _font(self, emoji: bool, size: int):
        from PIL import ImageFont
        key = (emoji, size)
        if key not in self._fonts:
            if emoji:
                path, native = self.emoji
                self._fonts[key] = ImageFont.truetype(path, native or size)
            elif self.text_path:
                self._fonts[key] = ImageFont.truetype(self.text_path, size)
            else:
                self._fonts[key] = ImageFont.load_default(size)
        return self._fonts[key]

    def _run(self, run: str, emoji: bool, size: int):
        from PIL import Image, ImageDraw
        key = (run, emoji, size)
        if key in self._runs:
            return self._runs[key]
        sw = max(2, round(size * 0.07))                # outline thickness
        line_h = int(size * 1.35) + 2 * sw
        if emoji:
            if not self.emoji:
                raise EmojiUnavailable("no colour-emoji font found")
            native = self.emoji[1]
            fs = native or size
            probe = Image.new("RGBA", (int(fs * 2 * len(run)) + 40, int(fs * 1.8)), (0, 0, 0, 0))
            try:
                ImageDraw.Draw(probe).text((20, 10), run, font=self._font(True, size), embedded_color=True)
            except Exception as e:  # noqa: BLE001
                raise EmojiUnavailable(str(e)) from e
            box = probe.getbbox()
            if not box:
                raise EmojiUnavailable("emoji font drew nothing")
            glyph = probe.crop(box)
            if native:
                k = size / native
                glyph = glyph.resize((max(1, round(glyph.width * k)), max(1, round(glyph.height * k))),
                                     Image.LANCZOS)
            img = Image.new("RGBA", (glyph.width + 2 * sw, line_h), (0, 0, 0, 0))
            img.paste(glyph, (sw, (line_h - glyph.height) // 2), glyph)
        else:
            font = self._font(False, size)
            img = Image.new("RGBA", (int(font.getlength(run)) + 2 * sw + 2, line_h), (0, 0, 0, 0))
            ImageDraw.Draw(img).text((sw, sw), run, font=font, fill=self.color + (255,),
                                     stroke_width=sw, stroke_fill=(0, 0, 0, 255))
        self._runs[key] = img
        return img

    def _token(self, token: str, size: int):
        from PIL import Image
        parts = [self._run(r, bool(EMOJI_RE.fullmatch(r)), size) for r in EMOJI_RE.split(token) if r]
        gap = round(size * 0.03)
        w = sum(p.width for p in parts) + gap * (len(parts) - 1)
        img = Image.new("RGBA", (w, parts[0].height), (0, 0, 0, 0))
        x = 0
        for p in parts:
            img.alpha_composite(p, (x, 0))
            x += p.width + gap
        return img

    # -- public ---------------------------------------------------------------------------
    def render(self, text: str):
        """Return an RGBA image exactly self.W wide with the heading centred on 1-2 big lines."""
        from PIL import Image, ImageFilter
        base = round(min(self.W, self.H) * 0.115)
        max_w = int(self.W * 0.92)
        words = [t for t in text.split(" ") if t]

        def measure(size):
            space = round(size * 0.28)
            toks = [self._token(t, size) for t in words]
            return space, toks, lambda ts: sum(t.width for t in ts) + space * (len(ts) - 1)

        lines, size, space, width_of = None, base, 0, None
        for f in (1.0, 0.95, 0.9, 0.85, 0.8):                 # 1) one line, shrinking a little if needed
            size = round(base * f)
            space, toks, width_of = measure(size)
            if width_of(toks) <= max_w:
                lines = [toks]
                break
        if lines is None:                                      # 2) two balanced lines, full size first
            for f in (1.0, 0.92, 0.84, 0.76, 0.68, 0.6, 0.52, 0.45):
                size = round(base * f)
                space, toks, width_of = measure(size)
                if len(toks) < 2:
                    lines = [toks]
                else:
                    i = min(range(1, len(toks)),
                            key=lambda k: max(width_of(toks[:k]), width_of(toks[k:])))
                    lines = [toks[:i], toks[i:]]
                if max(width_of(ln) for ln in lines) <= max_w:
                    break
        widths = [width_of(ln) for ln in lines]

        line_h = lines[0][0].height
        pad = 16
        canvas = Image.new("RGBA", (self.W, line_h * len(lines) + 2 * pad), (0, 0, 0, 0))
        y = pad
        for ln, w in zip(lines, widths):
            x = (self.W - w) // 2
            for t in ln:
                canvas.alpha_composite(t, (x, y))
                x += t.width + space
            y += line_h
        shadow = Image.new("RGBA", canvas.size, (0, 0, 0, 0))     # soft drop shadow for readability
        shadow.putalpha(canvas.split()[3].filter(ImageFilter.GaussianBlur(7)).point(lambda a: int(a * 0.75)))
        out = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
        out.alpha_composite(shadow, (0, 6))
        out.alpha_composite(canvas)
        return out

    def save(self, text: str, path: Path) -> bool:
        """Render to `path`. Falls back to text without emojis if no colour-emoji font works."""
        try:
            img = self.render(text)
        except EmojiUnavailable as e:
            log(f"  (emojis could not be drawn: {e}; heading will be shown without them)")
            self.emoji = None
            self._runs.clear()
            img = self.render(EMOJI_RE.sub("", text).strip() or "WATCH THIS")
        img.save(path)
        self.last_height = img.height
        return True


def heading_y(layout: str, video_h: int, img_h: int) -> int:
    if layout in ("auto", "blur", "crop", "split"):   # centre of the top band above gameplay
        return max(int(video_h * 0.075), int(video_h * 0.17 - img_h / 2))
    return int(video_h * 0.05)


def preview_heading(args) -> None:
    """--preview-heading "TEXT": save heading_preview.png so you can check fonts/emojis in seconds."""
    try:
        from PIL import Image
        r = HeadingRenderer(1080, 1920, args.heading_font, args.heading_color)
    except ImportError:
        die("Headings need Pillow.  Run:  pip install pillow")
    text = tidy_heading(args.preview_heading)
    tmp = Path("heading_preview_raw.png")
    r.save(text, tmp)
    head = Image.open(tmp)
    tmp.unlink(missing_ok=True)
    bg = Image.new("RGBA", (1080, 1920), (70, 80, 140, 255))
    bg.alpha_composite(head, (0, heading_y("blur", 1920, head.height)))
    out = Path("heading_preview.png").resolve()
    bg.convert("RGB").save(out)
    log(f"Heading: {text}")
    log(f"Text font : {r.text_path or 'Pillow default'}")
    log(f"Emoji font: {r.emoji[0] if r.emoji else 'NONE FOUND (emojis will be skipped)'}")
    log(f"Preview saved: {out}")


# --------------------------------------------------------------------------- 5. cutting
def clamp_crop(box: tuple[int, int, int, int], frame_w: int, frame_h: int
               ) -> tuple[int, int, int, int]:
    frame_w -= frame_w % 2
    frame_h -= frame_h % 2
    x, y, width, height = box
    x = max(0, min(x, frame_w - 2))
    y = max(0, min(y, frame_h - 2))
    width = max(2, min(width, frame_w - x))
    height = max(2, min(height, frame_h - y))
    x, y, width, height = x - x % 2, y - y % 2, width - width % 2, height - height % 2
    return x, y, width, height


def gameplay_crop(frame_w: int, frame_h: int,
                  facecam: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    target_ratio = 1080 / (1920 - round(1920 * 0.35))
    usable_h = frame_h
    if frame_w / frame_h > 1.2:
        usable_h -= round(frame_h * FOOTER_CROP_RATIO)
        usable_h -= usable_h % 2
    crop_w = min(frame_w, round(usable_h * target_ratio))
    crop_h = min(usable_h, round(crop_w / target_ratio))
    max_x, max_y = frame_w - crop_w, usable_h - crop_h
    cam_x, cam_y, cam_w, cam_h = facecam
    candidates = set(range(0, max_x + 1, max(2, max_x // 24 or 2)))
    candidates.update((0, max_x, max_x // 2))

    def cost(x: int) -> tuple[int, int]:
        overlap_w = max(0, min(x + crop_w, cam_x + cam_w) - max(x, cam_x))
        overlap_h = max(0, min(max_y // 2 + crop_h, cam_y + cam_h) -
                        max(max_y // 2, cam_y))
        return overlap_w * overlap_h, abs(x - max_x // 2)

    crop_x = min(candidates, key=cost)
    crop_y = max_y // 2
    return clamp_crop((crop_x, crop_y, crop_w, crop_h), frame_w, frame_h)


def select_largest_facecam_cluster(
    clusters: list[list[tuple[int, int, int, int, int]]], minimum_samples: int
) -> list[tuple[int, int, int, int, int]] | None:
    persistent = [cluster for cluster in clusters if len(cluster) >= minimum_samples]
    if not persistent:
        return None

    def median_face_area(cluster: list[tuple[int, int, int, int, int]]) -> int:
        areas = sorted(item[3] * item[4] for item in cluster)
        return areas[len(areas) // 2]

    return max(persistent, key=lambda cluster: (median_face_area(cluster), len(cluster)))


def detect_facecam_regions(video: Path, manual_box: tuple[int, int, int, int] | None = None
                           ) -> tuple[tuple[int, int, int, int], tuple[int, int, int, int]] | None:
    """Find a persistent face and infer facecam/gameplay crops from sampled frames."""
    frame_w, frame_h = probe_size(video)
    if manual_box:
        x, y, width, height = manual_box
        if x + width > frame_w or y + height > frame_h:
            die(f"--facecam-box {x},{y},{width},{height} exceeds source size {frame_w}x{frame_h}.")
        cam = clamp_crop(manual_box, frame_w, frame_h)
        return cam, gameplay_crop(frame_w, frame_h, cam)

    try:
        import av
        import cv2
    except ImportError:
        die("Automatic facecam layout needs PyAV and OpenCV. Run: pip install av opencv-python-headless")

    duration = probe_duration(video)
    if duration <= 0:
        return None
    model = Path(__file__).resolve().parent / "models" / "face_detection_yunet_2026may.onnx"
    if not model.is_file():
        die(f"YuNet model is missing: {model}. Restore the models folder before using --layout auto.")
    sample_count = min(16, max(8, int(duration / 10)))
    detector = cv2.FaceDetectorYN.create(str(model), "", (320, 320), 0.65, 0.3, 5000)
    container = av.open(str(video))
    stream = container.streams.video[0]
    if stream.time_base is None:
        die(f"Could not determine video timestamps for facecam detection: {video}")
    clusters: list[list[tuple[int, int, int, int, int]]] = []
    try:
        for sample in range(sample_count):
            at = duration * (sample + 0.5) / sample_count
            container.seek(int(at / float(stream.time_base)), stream=stream, backward=True)
            frame = next((f for f in container.decode(stream)
                          if f.pts is not None and float(f.pts * stream.time_base) >= at), None)
            if frame is None:
                continue
            image = frame.to_ndarray(format="bgr24")
            h, w = image.shape[:2]
            scale = min(1.0, 960 / w)
            small = cv2.resize(image, (round(w * scale), round(h * scale))) if scale < 1 else image
            detector.setInputSize((small.shape[1], small.shape[0]))
            _, faces = detector.detect(small)
            if faces is None:
                continue
            for face in faces:
                fx, fy, fw, fh = face[:4]
                x, y, fw, fh = (round(value / scale) for value in (fx, fy, fw, fh))
                if fw < max(36, round(min(frame_w, frame_h) * 0.065)):
                    continue
                cx, cy = x + fw / 2, y + fh / 2
                match = None
                for cluster in clusters:
                    prior = cluster[-1]
                    px, py, pw, ph = prior[1:]
                    if prior[0] == sample:
                        continue
                    if (abs(cx - (px + pw / 2)) <= frame_w * 0.10
                            and abs(cy - (py + ph / 2)) <= frame_h * 0.12
                            and 0.5 <= fw / pw <= 2.0):
                        match = cluster
                        break
                detection = (sample, x, y, fw, fh)
                if match is None:
                    clusters.append([detection])
                else:
                    match.append(detection)
    finally:
        container.close()

    threshold = max(3, (sample_count + 2) // 3)
    best = select_largest_facecam_cluster(clusters, threshold)
    if best is None:
        return None

    def median(index: int) -> int:
        return sorted(item[index] for item in best)[len(best) // 2]

    face_x, face_y, face_w, face_h = (median(i) for i in range(1, 5))
    face_cx, face_cy = face_x + face_w / 2, face_y + face_h / 2

    if frame_h / frame_w >= 1.2 and face_w >= frame_w * 0.18 and face_cy < frame_h * 0.62:
        split_y = max(
            round(frame_h * 0.35),
            min(round(frame_h * 0.65), round(face_y + face_h + frame_h * 0.23)),
        )
        split_y -= split_y % 2
        cam = (0, 0, frame_w, split_y)
        game = (0, split_y, frame_w, frame_h - split_y)
        return clamp_crop(cam, frame_w, frame_h), clamp_crop(game, frame_w, frame_h)

    cam_w = min(round(frame_w * 0.44), max(round(frame_w * 0.18), round(face_w * 4)))
    cam_h = round(cam_w * 9 / 16)
    cam_x = round(face_cx - cam_w / 2)
    cam_y = round(face_cy - cam_h * 0.45)
    cam = clamp_crop((cam_x, cam_y, cam_w, cam_h), frame_w, frame_h)
    return cam, gameplay_crop(frame_w, frame_h, cam)


def build_filter(layout: str, ass_file: str | None = None, heading_y: int | None = None,
                 heading_secs: float = 0.0,
                 facecam_rect: tuple[int, int, int, int] | None = None,
                 game_rect: tuple[int, int, int, int] | None = None,
                 trim_footer: bool = False) -> str:
    cap = f",ass={ass_file}" if ass_file else ""
    end = "[vb]" if heading_y is not None else "[v]"
    if layout == "blur":      # gameplay centred over a blurred, zoomed copy of itself
        core = ("[0:v]split=2[bg][fg];"
                "[bg]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,boxblur=25:3[bgb];"
                "[fg]scale=1080:-2[fgs];"
                f"[bgb][fgs]overlay=(W-w)/2:(H-h)/2,format=yuv420p{cap}{end}")
    elif layout == "crop":    # centre crop filling the whole 9:16 frame
        crop = f"crop=iw:2*floor(ih*{(1 - FOOTER_CROP_RATIO) / 2:.3f}):0:0," if trim_footer else ""
        core = f"[0:v]{crop}scale=-2:1920,crop=1080:1920,format=yuv420p{cap}{end}"
    elif layout == "split":
        if facecam_rect is None or game_rect is None:
            raise ValueError("split layout requires facecam and gameplay crop regions")
        cam_x, cam_y, cam_w, cam_h = facecam_rect
        game_x, game_y, game_w, game_h = game_rect
        top_h = round(1920 * 0.35)
        bottom_h = 1920 - top_h
        core = (
            f"[0:v]split=2[cam0][game0];"
            f"[cam0]crop={cam_w}:{cam_h}:{cam_x}:{cam_y},"
            f"scale=1080:{top_h}:force_original_aspect_ratio=increase,crop=1080:{top_h}[cam];"
            f"[game0]crop={game_w}:{game_h}:{game_x}:{game_y},"
            f"scale=1080:{bottom_h}:force_original_aspect_ratio=increase,crop=1080:{bottom_h}[game];"
            f"[cam][game]vstack=inputs=2,format=yuv420p{cap}{end}"
        )
    else:                     # keep original shape
        core = f"[0:v]format=yuv420p{cap}{end}"
    if heading_y is None:
        return core
    enable = f":enable='between(t,0,{heading_secs:g})'" if heading_secs > 0 else ""
    return core + f";[vb][1:v]overlay=0:{heading_y}{enable}[v]"   # input 1 = the heading PNG


def cut_clips(video: Path, clips: list[dict], segments: list[dict], work: Path, args,
              gpu_available: bool = True) -> None:
    video, work = video.resolve(), work.resolve()  # FFmpeg runs inside the captions folder
    captions = args.captions
    if captions and not has_ass_filter():
        log("Your FFmpeg has no subtitle (libass) support - cutting WITHOUT captions. "
            "Install the 'full' build:  winget install Gyan.FFmpeg")
        captions = False
    cap_dir = work / "captions"
    cap_dir.mkdir(exist_ok=True)
    head_dir = work / "headings"
    head_dir.mkdir(exist_ok=True)
    layout = args.layout
    facecam_rect = game_rect = None
    if layout == "auto":
        regions = detect_facecam_regions(video, args.facecam_box)
        if regions:
            facecam_rect, game_rect = regions
            layout = "split"
            log(f"Facecam found at {facecam_rect}; stacking it above cropped gameplay.")
        else:
            layout = "crop"
            log("No persistent facecam found; gameplay will fill the 9:16 frame with a center crop.")
    source_w, source_h = probe_size(video)
    trim_footer = layout == "crop" and source_w / source_h > 1.2
    width, height = (1080, 1920) if layout in ("blur", "crop", "split") else (source_w, source_h)
    output_layout = f"auto_{layout}" if args.layout == "auto" else layout
    out_dir = work / f"clips_{output_layout}_{'captioned' if captions else 'plain'}"
    out_dir.mkdir(exist_ok=True)

    renderer = None
    if args.heading:
        try:
            renderer = HeadingRenderer(width, height, args.heading_font, args.heading_color)
        except ImportError:
            log("Headings need Pillow - cutting WITHOUT headings.  Run:  pip install pillow")

    state = {"gpu": gpu_available}
    made, failed, report = 0, 0, []

    def encode(vf: str, c: dict, tmp: Path, head_png: Path | None) -> tuple[bool, str]:
        common = ["-ss", f"{c['start']:.2f}", "-i", str(video)]
        if head_png:
            common += ["-i", str(head_png)]          # must come before -t so -t applies to the output
        common += ["-t", f"{c['end'] - c['start']:.2f}", "-filter_complex", vf,
                   "-map", "[v]", "-map", "0:a:0?"]
        tail = ["-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", str(tmp)]
        ok, err = False, ""
        if state["gpu"]:
            ok, err = ffmpeg(common + GPU_ENC + tail, cwd=cap_dir)
            if not ok and re.search(r"nvenc|cuda|nvcuda|driver|encoder", err, re.I):
                log(f"  GPU encoder (NVENC) failed: {err[-500:]}")
                log("  Switching to CPU encoding. Update the NVIDIA driver or use an FFmpeg build "
                    "compatible with the installed driver to enable NVENC.")
                state["gpu"] = False
        if not ok:
            ok, err = ffmpeg(common + CPU_ENC + tail, cwd=cap_dir)
        return ok and tmp.is_file() and tmp.stat().st_size > 20_000, err

    for n, c in enumerate(clips, 1):
        name = f"{n:03d}_{stamp(c['start'])}_s{int(c['score'])}_{slugify(c['title'], 35)}.mp4"
        out, tmp = out_dir / name, out_dir / f".{n:03d}.tmp.mp4"
        heading = tidy_heading(c.get("heading") or "", c.get("title") or "") if renderer else ""
        report.append({"file": name, "start": c["start"], "end": c["end"], "score": c["score"],
                       "title": c["title"], "reason": c["reason"]})
        if out.is_file() and out.stat().st_size > 20_000:
            made += 1
            continue

        ass_name, head_png, head_y = None, None, None
        if captions:
            words = clip_words(segments, c["start"], c["end"])
            if words:
                ass_name = f"sub_{n:03d}.ass"
                (cap_dir / ass_name).write_text(
                    build_ass(words, width, height, args.font, args.caption_style), encoding="utf-8")
        if renderer and heading:
            head_png = head_dir / f"head_{n:03d}.png"
            try:
                renderer.save(heading, head_png)
                head_y = heading_y(layout, height, renderer.last_height)
            except Exception as e:  # noqa: BLE001 - never lose a clip because of its title card
                log(f"  [{n}] heading could not be drawn ({e}); continuing without it")
                head_png = None

        # best version first, then progressively simpler ones so a clip is never lost
        tries = []
        if ass_name and head_png:
            tries.append((ass_name, head_png))
        if head_png:
            tries.append((None, head_png))
        if ass_name:
            tries.append((ass_name, None))
        tries.append((None, None))

        ok, err = False, ""
        for i, (a, h) in enumerate(tries):
            vf = build_filter(layout, a, head_y if h else None, args.heading_secs,
                              facecam_rect, game_rect, trim_footer)
            ok, err = encode(vf, c, tmp, h)
            if ok:
                break
            if i + 1 < len(tries):
                log(f"  [{n}] encode failed ({err[-150:]}); retrying with a simpler version")

        if ok:
            os.replace(tmp, out)
            made += 1
            log(f"  [{n}/{len(clips)}] {name}")
        else:
            failed += 1
            tmp.unlink(missing_ok=True)
            log(f"  [{n}/{len(clips)}] FAILED: {err[-300:]}")

    write_json(work / "clips.json", report, indent=1)
    (work / "titles.txt").write_text(
        "\n".join(f"{r['file']} | score {r['score']:g} | {r['title']}" for r in report),
        encoding="utf-8")
    log(f"\nDone: {made} clips ready, {failed} failed.")
    log(f"Clips folder : {out_dir}")
    log(f"Titles list  : {work / 'titles.txt'}")


# --------------------------------------------------------------------------- main
def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Auto-clip a stream VOD into vertical highlight clips.")
    p.add_argument("source", nargs="?", help="YouTube or Twitch link (VOD or clip), or a local video file")
    p.add_argument("--game", default="GTA 6", help="game name given to the LLM (default: GTA 6)")
    p.add_argument("--min-score", type=float, default=7, help="keep clips scored >= this, 1-10 (default 7)")
    p.add_argument("--min-len", type=int, default=20, help="shortest clip in seconds (default 20)")
    p.add_argument("--max-len", type=int, default=60, help="longest clip in seconds (default 60)")
    p.add_argument("--layout", choices=["auto", "blur", "crop", "original"], default="auto",
                   help="auto = detect and stack facecam over gameplay, or crop if none is found (default)")
    p.add_argument("--facecam-box", type=parse_box, default=None, metavar="X,Y,W,H",
                   help="manually set the facecam region in source pixels when automatic detection misses")
    p.add_argument("--whisper", default="small", help="faster-whisper model: base, small, medium (default small)")
    p.add_argument("--lang", default=None, help="speech language code, e.g. en, hi (default: auto-detect)")
    p.add_argument("--cpu-limit", type=parse_cpu_limit, default=None, metavar="PERCENT",
                   help="hard-limit this process and its child processes to this percent of total CPU "
                        "(Windows only; e.g. 50)")
    p.add_argument("--height", type=int, default=2160, help="download resolution cap (default 2160)")
    p.add_argument("--provider", choices=["deepseek", "ollama"], default="deepseek",
                   help="LLM provider: cloud DeepSeek (default) or local Ollama")
    p.add_argument("--model", default=None,
                   help="LLM model (default: deepseek-chat for DeepSeek, qwen3:8b for Ollama)")
    p.add_argument("--ollama-url", default="http://localhost:11434/v1",
                   help="Ollama OpenAI-compatible API URL (default http://localhost:11434/v1)")
    p.add_argument("--out", default="output", help="output folder (default ./output)")
    p.add_argument("--cookies-from-browser", default=None, metavar="BROWSER",
                   help="use your logged-in browser cookies (firefox, chrome, edge) for private, "
                        "subscriber-only or bot-checked videos; Firefox is the most reliable on Windows")
    p.add_argument("--no-heading", dest="heading", action="store_false",
                   help="do not draw the big hook heading (with emojis) on each clip")
    p.add_argument("--heading-color", default="FFE600", help="heading text colour as hex (default FFE600 yellow)")
    p.add_argument("--heading-font", default=None, help="path to a bold .ttf font for the heading "
                   "(default: Impact on Windows)")
    p.add_argument("--heading-secs", type=float, default=0,
                   help="show the heading only for the first N seconds (default 0 = whole clip)")
    p.add_argument("--preview-heading", metavar="TEXT", default=None,
                   help="render heading_preview.png for TEXT (include emojis) and exit; checks fonts quickly")
    p.add_argument("--no-captions", dest="captions", action="store_false",
                   help="do not burn captions into the clips")
    p.add_argument("--font", default="Arial", help="caption font name (default Arial)")
    p.add_argument("--caption-style", choices=["reaction", "colorful", "phrase-color", "classic"],
                   default="reaction",
                   help="reaction = white captions with a red spoken word + pop-in (default), "
                        "colorful = changing accent + pop-in, phrase-color = whole phrase coloured, "
                        "classic = white with yellow word")
    p.add_argument("--force", action="store_true", help="ignore cached transcript / LLM results")
    return p.parse_args()


def main() -> None:
    for stream in (sys.stdout, sys.stderr):  # never crash on emoji / Hindi titles in a Windows console
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass

    from dotenv import load_dotenv
    load_dotenv(Path(__file__).resolve().parent / ".env", override=False)

    args = parse_args()
    if args.model is None:
        args.model = "qwen3:8b" if args.provider == "ollama" else "deepseek-chat"
    if args.preview_heading:
        preview_heading(args)
        return
    if args.cpu_limit is not None:
        limit_process_cpu(args.cpu_limit)
    if not args.source:
        die("Give a YouTube/Twitch link or a video file.  Example:  python clipper.py \"<link>\"")
    need_ffmpeg()
    gpu_available, gpu_error = check_nvenc()
    if not gpu_available:
        log("NVENC unavailable; clips will use CPU encoding.")
        if gpu_error:
            log(f"  FFmpeg: {gpu_error[-500:]}")
        log("  Update the NVIDIA driver or use an FFmpeg build compatible with the installed driver "
            "to enable GPU encoding.")
    out_root = Path(args.out).resolve()
    out_root.mkdir(parents=True, exist_ok=True)

    video, work, title = get_video(args.source, out_root, args.height, args.cookies_from_browser)
    log(f"Working folder: {work}")
    audio = load_audio(video, work)
    duration = probe_duration(video) or audio.stat().st_size / (SR * 4)

    short = duration <= args.max_len + 15   # already clip-sized (a Twitch clip, a Short...)
    if short:
        log(f"This video is only {duration:.0f}s long - using the whole thing as ONE clip "
            "(no highlight search).")
    segments = transcribe(audio, args, work, required=not short) if (args.captions or not short) else []
    del audio

    if short:
        clips = [{"start": 0.0, "end": round(duration, 2), "score": 10, "title": title,
                  "reason": ""}]
    else:
        cands = find_candidates(segments, duration, args, work)
        clips = select_clips(cands, segments, duration, args)
    log(f"\n{len(clips)} clips selected" + ("." if short else f" (score >= {args.min_score:g}, no maximum)."))
    if not clips:
        log("Nothing met the bar. Try a lower --min-score (e.g. 6).")
        return
    assign_headings(clips, segments, work, args)
    cut_clips(video, clips, segments, work, args, gpu_available)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nStopped. Run the same command again to resume where it left off.")
        sys.exit(130)
