# gta-6-clipper

Automatically creates vertical highlight clips from a YouTube/Twitch VOD or a
local video. It transcribes the audio with faster-whisper, selects highlights
using the DeepSeek API, then renders clips with captions and optional headings.

## Requirements

- Python 3.12 or 3.13 (verified on Windows)
- FFmpeg and ffprobe available on `PATH`
- A DeepSeek API key for highlight selection and headings

Python 3.15 is not currently supported on Windows: `faster-whisper` depends
on ONNX Runtime, which does not currently provide a compatible Python 3.15
wheel. Use Python 3.12 or 3.13 rather than the newest installed interpreter.

Install FFmpeg using your platform's package manager. On Windows:

```powershell
winget install Gyan.FFmpeg
```

## Install

From the project directory:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

Use `py -3.13` instead if you want to create the environment with Python 3.13.
On macOS/Linux, create the environment with `python3.12 -m venv .venv` (or
`python3.13 -m venv .venv`), then activate it with:

```sh
source .venv/bin/activate
```

The YuNet face-detection model and its license are included under `models/`.
For an NVIDIA GPU, install the CUDA runtime packages supported by
faster-whisper:

```sh
python -m pip install nvidia-cublas-cu12 nvidia-cudnn-cu12
```

The script falls back to CPU encoding/transcription when GPU acceleration is
unavailable.

## Run

Set the API key in the current terminal session:

```powershell
$env:DEEPSEEK_API_KEY = "your-key"
```

```sh
export DEEPSEEK_API_KEY="your-key"
```

Then run with a video URL or a local video:

```sh
python clipper.py "https://www.youtube.com/watch?v=VIDEO_ID"
python clipper.py "https://www.twitch.tv/videos/123456789" --game "GTA 6"
python clipper.py "my_stream.mp4" --no-heading
```

If `DEEPSEEK_API_KEY` is not set, the script prompts for it without echoing
the input. Results and resumable intermediate files are written to `output/`.
See `python clipper.py --help` for all options.

`clipper_colab.ipynb` provides a Google Colab workflow; upload both
`clipper.py` and the `models/` directory to Drive as described in the notebook.
