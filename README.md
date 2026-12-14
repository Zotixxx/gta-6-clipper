# gta-6-clipper

Turn long YouTube or Twitch videos, VODs, and local video files into vertical
highlight clips. The clipper transcribes speech, finds potential highlights
with DeepSeek or a local Ollama model, then creates clips with captions and
optional AI-written headings.

## Features

- Finds and scores highlight moments from a transcript
- Creates vertical clips with captions and optional headings
- Resumes work using saved files in `output/`
- Uses DeepSeek online or Ollama locally
- Accepts YouTube/Twitch links and local video files

## Quick start on Windows

You need Git and PowerShell. The setup script installs Python 3.13 if needed,
creates a virtual environment, installs the Python packages, and installs
FFmpeg with winget if it is missing.

1. Clone the repository and enter the project folder:

   ```powershell
   git clone https://github.com/Zotixxx/gta-6-clipper.git
   Set-Location gta-6-clipper
   ```

2. Run setup. If PowerShell blocks the script, allow scripts for this terminal
   only, then run it:

   ```powershell
   Set-ExecutionPolicy -Scope Process -ExecutionPolicy RemoteSigned
   .\setup.ps1
   ```

3. Configure a provider:

   - **DeepSeek:** create a `.env` file in the project folder and add your key:

     ```dotenv
     DEEPSEEK_API_KEY=your-deepseek-api-key
     ```

     Or set `DEEPSEEK_API_KEY` in your Windows user environment variables and
     open a new PowerShell window. Keep your key private; `.env` is ignored by
     Git and should never be committed.

   - **Ollama:** install [Ollama](https://ollama.com/download), start it, and
     download a model:

     ```powershell
     ollama pull qwen3:8b
     ```

4. Activate the environment and run the clipper:

   ```powershell
   .\.venv\Scripts\Activate.ps1
   python .\clipper.py "https://www.youtube.com/watch?v=VIDEO_ID"
   ```

The first run may download the Whisper speech model. Clips and resumable
intermediate files are saved in `output/`.

## Other operating systems

The setup script is for Windows. On macOS or Linux, install Python 3.12 or
3.13 and FFmpeg (including `ffprobe`) with your package manager, then run:

```sh
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

Use `python3.13` instead if that is your installed Python version. For the
Instagram uploader, install its browser once after installing requirements:

```sh
python -m playwright install chromium
```

Configure DeepSeek with a project-root `.env` as shown above, or set the key
in the current shell:

```sh
export DEEPSEEK_API_KEY="your-deepseek-api-key"
```

## Examples

```sh
# YouTube
python clipper.py "https://www.youtube.com/watch?v=VIDEO_ID"

# Twitch VOD
python clipper.py "https://www.twitch.tv/videos/123456789" --game "GTA 6"

# Local video, without headings
python clipper.py "my_stream.mp4" --no-heading

# Local video with Ollama
python clipper.py "my_stream.mp4" --provider ollama --model qwen3:8b

# See all options
python clipper.py --help
```

If DeepSeek is selected and no key is configured, the program asks for one
without showing what you type. For local processing, use a local video with
Ollama; the video and transcript are not sent to a cloud provider. Models
must be downloaded before offline use.

## Troubleshooting

- **Python version:** use Python 3.12 or 3.13. The Windows setup script uses
  Python 3.13.
- **Missing FFmpeg:** install FFmpeg and make sure both `ffmpeg` and `ffprobe`
  are available on `PATH`. On Windows, rerun `.\setup.ps1`.
- **DeepSeek key prompt:** make sure the `.env` file is beside `clipper.py`,
  the variable is named `DEEPSEEK_API_KEY`, and the key is not blank. A
  process-level environment variable takes precedence over `.env`.
- **YouTube download errors:** update yt-dlp with
  `python -m pip install --upgrade yt-dlp`. Some videos may require browser
  cookies or may be temporarily unavailable.
- **GPU setup:** the clipper can use CPU when GPU acceleration is unavailable.
  For an NVIDIA GPU, install the CUDA runtime packages supported by
  faster-whisper:

  ```sh
  python -m pip install nvidia-cublas-cu12 nvidia-cudnn-cu12
  ```

The YuNet face-detection model and its license are included in `models/`.
`clipper_colab.ipynb` contains a separate Google Colab workflow.
