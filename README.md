# gta-6-clipper

Automatically creates vertical highlight clips from a YouTube/Twitch VOD or a
local video. It transcribes the audio with faster-whisper, selects highlights
using DeepSeek or a local Ollama model, then renders clips with captions and
optional headings.

## Requirements

- Python 3.12 or 3.13 (verified on Windows)
- FFmpeg and ffprobe available on `PATH` (automatically installed with winget
  on Windows if missing)
- A DeepSeek API key for cloud LLM use, or Ollama for local LLM use

Python 3.15 is not currently supported on Windows: `faster-whisper` depends
on ONNX Runtime, which does not currently provide a compatible Python 3.15
wheel. Use Python 3.12 or 3.13 rather than the newest installed interpreter.

## Quick start (Windows)

Clone the repository and run the setup script from the project directory:

```powershell
git clone https://github.com/Zotixxx/gta-6-clipper.git
Set-Location gta-6-clipper
.\setup.ps1
```

The script installs Python 3.13 if needed, creates `.venv`, installs the
Python requirements, and installs FFmpeg if it is missing. To use DeepSeek,
set the API key persistently using either option below. Then open a new
PowerShell window, activate the environment, and run a video:

```powershell
.\.venv\Scripts\Activate.ps1
python .\clipper.py "https://www.youtube.com/watch?v=VIDEO_ID"
```

For local Ollama use, no DeepSeek key is required, but Ollama must be installed
and its local service must be running. See
[Run fully locally with Ollama](#run-fully-locally-with-ollama).

## Persistent DeepSeek key

The project-root `.env` file is the preferred option. Create `.env` beside
`clipper.py` and add:

```dotenv
DEEPSEEK_API_KEY=sk-your-key
```

`.env` is ignored by Git. Alternatively, persist the key in your Windows user
environment (then restart PowerShell):

```powershell
[System.Environment]::SetEnvironmentVariable("DEEPSEEK_API_KEY", "sk-your-key", "User")
```

An already-set process environment variable takes precedence over `.env`, so
the existing `$env:DEEPSEEK_API_KEY` workflow continues to work.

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

## Run with DeepSeek

The key can come from the project-root `.env`, the persistent Windows user
environment variable, or the current terminal session:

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

## Run fully locally with Ollama

Install [Ollama](https://ollama.com/download), then download a model once:

```sh
ollama pull qwen3:8b
```

Keep the Ollama service running (the desktop app starts it automatically; if
using the CLI service, run `ollama serve`). Then use a local media file:

```sh
python clipper.py "my_stream.mp4" --provider ollama --model qwen3:8b
```

The default Ollama endpoint is `http://localhost:11434/v1`. Override it with
`--ollama-url` if your local server uses a different address. Ollama mode
doesn't ask for or send a DeepSeek API key.

For a fully local processing run, use a local video file rather than a
YouTube/Twitch URL. On first use, faster-whisper may download its speech model
from Hugging Face; the Ollama model also needs to be pulled first. After both
models are cached and FFmpeg is installed, transcription, highlight selection,
heading generation, and rendering run on your machine without sending the
video or transcript to a cloud service. Local inference may be slower and
model quality depends on your hardware and the Ollama model selected.

`clipper_colab.ipynb` provides a Google Colab workflow; upload both
`clipper.py` and the `models/` directory to Drive as described in the notebook.
