# 🎬 GTA 6 Clipper

<p align="center">
  <strong>One stream in. A queue of vertical, captioned Reels out.</strong><br>
  Find the moments, render the clips, and schedule Instagram uploads with one command.
</p>

<p align="center">
  <a href="https://github.com/Zotixxx/gta-6-clipper/stargazers"><img src="https://img.shields.io/github/stars/Zotixxx/gta-6-clipper?style=social" alt="GitHub stars"></a>
  <a href="https://github.com/Zotixxx/gta-6-clipper/actions/workflows/tests.yml"><img src="https://github.com/Zotixxx/gta-6-clipper/actions/workflows/tests.yml/badge.svg" alt="Tests"></a>
  <img src="https://img.shields.io/badge/Python-3.13-blue" alt="Python 3.13">
  <img src="https://img.shields.io/badge/Windows-automated_uploads-0078D4" alt="Windows automated uploads">
  <img src="https://img.shields.io/badge/AI-Ollama%20%7C%20DeepSeek-7c3aed" alt="Ollama or DeepSeek">
</p>

<p align="center">
  <img src="assets/readme/scooter-chase.gif" width="30%" alt="Vertical GTA clip: scooter chase">
  <img src="assets/readme/mud-racing.gif" width="30%" alt="Vertical GTA clip: muddy off-road race">
  <img src="assets/readme/tank-battle.gif" width="30%" alt="Vertical GTA clip: tank battle">
</p>

<p align="center">
  <em>Real previews from generated clips · auto-crop · captions · ready for Reels</em>
</p>

> **Quick start:** run `python .\main.py "YOUR_VOD_URL"` to generate clips and
> queue them for hourly Instagram uploads.

## ✨ What it does

- **Finds the moments:** transcribes long YouTube/Twitch VODs or local videos,
  then scores highlight candidates with Ollama or DeepSeek.
- **Makes vertical clips:** automatically crops gameplay and facecam, with
  optional headings and word-by-word captions.
- **Queues uploads:** copies each generated clip to the pending queue once and
  schedules one Instagram Reel per hour on Windows.
- **Resumes safely:** keeps generated clips and intermediate results so a
  rerun can reuse completed work without re-queueing pending or uploaded clips.

## 📚 Contents

- [Quick start](#quick-start)
- [Run the workflow](#run-once-per-stream)
- [Manage scheduled uploads](#manage-the-uploader)
- [Where files go](#where-files-go)
- [Contributing](#contributing)
- [Generate clips only](#generate-clips-without-scheduling-uploads)
- [Other operating systems](#other-operating-systems)
- [License](#license)

## The workflow

1. Downloads or opens your video and transcribes it with faster-whisper.
2. Finds highlight moments with DeepSeek or a local Ollama model.
3. Renders vertical clips with captions and optional headings.
4. Copies generated clips to `videos/pending/` (not the full source video),
   preserving rendered clips in `output/` so reruns can reuse them.
5. Creates or updates a Windows Task Scheduler task to upload one queued clip
   each hour.

Uploads use a visible Chromium browser and your Instagram login session. Keep
your Windows account logged in and your computer awake and connected for the
scheduled uploads to run. The task repeats hourly, including when the queue is
empty, until you disable it.

## Quick start

The automated setup and Instagram scheduling workflow currently target Windows.

You need Git and PowerShell. The setup script installs Python 3.13 if needed,
creates `.venv`, installs the Python dependencies and Playwright's Chromium
browser, and installs FFmpeg with winget if it is missing.

1. Clone the repository:

   ```powershell
   git clone https://github.com/Zotixxx/gta-6-clipper.git
   Set-Location gta-6-clipper
   ```

2. Run setup. If PowerShell blocks the script, allow scripts for this terminal
   only:

   ```powershell
   Set-ExecutionPolicy -Scope Process -ExecutionPolicy RemoteSigned
   .\setup.ps1
   ```

3. Choose how the clipper finds highlights:

   - **DeepSeek:** create `.env` beside `clipper.py` and add your API key:

     ```dotenv
     DEEPSEEK_API_KEY=your-deepseek-api-key
     ```

     Or set `DEEPSEEK_API_KEY` in your Windows user environment variables and
     open a new PowerShell window. Keep the key private; `.env` is ignored by
     Git and should never be committed.

   - **Ollama:** install [Ollama](https://ollama.com/download), start it, and
     download a model:

     ```powershell
     ollama pull qwen3:8b
     ```

     Use `--provider ollama --model qwen3:8b` in the workflow command below.
     Local model requests can take longer than cloud requests; the clipper
     allows Ollama up to 10 minutes per request. A larger context/model may
     still require more memory or a smaller transcript workload. Ollama
     request attempts, timing, response size, and errors are appended to
     `ollama.log` beside `clipper.py`; prompts and model responses are not logged.

4. Activate the virtual environment:

   ```powershell
   .\.venv\Scripts\Activate.ps1
   ```

## Run once per stream

Use the combined entry point, `main.py` (not `clipper.py`), to generate clips
and schedule Instagram uploads in one run:

```powershell
python .\main.py "https://www.youtube.com/watch?v=VIDEO_ID"
```

For a Twitch VOD or local video:

```powershell
python .\main.py "https://www.twitch.tv/videos/123456789" --game "GTA 6"
python .\main.py "D:\Videos\my_stream.mp4"
```

With Ollama, pass its provider options after the video:

```powershell
python .\main.py "D:\Videos\my_stream.mp4" --provider ollama --model qwen3:8b
```

After generation, the launcher queues each rendered clip once and enables the
`GTA6ClipperUploader` scheduled task. It uploads **one clip per hourly run**,
so queued clips are spaced about an hour apart. The first upload opens
Chromium; log in to Instagram in the browser, then press Enter in the
terminal. The uploader saves the browser session for later runs.

The task uses the current Windows user's interactive session. Windows must be
awake, connected to the internet, and that user must be logged in when an
upload is due. The task is configured to run on battery power and to retry
missed start times when the computer becomes available. Uploads are automated
through the browser; Instagram can change its interface or require additional
verification. The scheduler detects the current Windows account automatically;
no username environment variable is needed. The upload task runs with standard
user privileges and does not require an administrator PowerShell window.

### Manage the uploader

Stop future scheduled runs (pending videos remain queued):

```powershell
python .\main.py --disable-schedule
```

Generate and queue clips without enabling or updating the scheduled task:

```powershell
python .\main.py --no-schedule "https://www.youtube.com/watch?v=VIDEO_ID"
```

To change the schedule, edit `upload.interval_hours` or `upload.max_per_run`
in `config.json`, then run `main.py` again. The default is one clip every hour.

## Where files go

- `output/`: source video, transcript, and generated clips
- `videos/pending/`: clips waiting for upload
- `videos/uploaded/`: successfully uploaded clips
- `videos/failed/`: clips that need attention after an upload error
- `uploader/chromium_profile/`: saved Instagram browser session
- `uploader/upload.log`: uploader activity

The first run may download the Whisper speech model. Results are saved so
generation can resume if interrupted. Clips already pending or uploaded are
not queued again on reruns. Failed uploads are moved to
`videos/failed/`; check the uploader log for the reason.

## Contributing

Contributions are welcome. Read [CONTRIBUTING.md](CONTRIBUTING.md) before
opening an issue or pull request. Bug reports and feature requests can be
submitted through the repository's [issue tracker](https://github.com/Zotixxx/gta-6-clipper/issues/new/choose).

## Generate clips without scheduling uploads

Run `clipper.py` directly if you only want local clips and do not want the
combined launcher to queue videos or enable the scheduled task:

```powershell
python .\clipper.py "https://www.youtube.com/watch?v=VIDEO_ID"
python .\clipper.py "D:\Videos\my_stream.mp4" --no-heading
```

Use `python .\main.py --help` or `python .\clipper.py --help` for available
options.

## Other operating systems

The automatic setup and Task Scheduler integration are for Windows. On
macOS/Linux, install Python 3.12 or 3.13 and FFmpeg (including `ffprobe`) with
your package manager, then install the dependencies:

```sh
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m playwright install chromium
```

Use `python3.13` instead if that is your installed Python version. You can run
`clipper.py` to generate clips; the included scheduled uploader uses Windows
Task Scheduler and is not supported on these platforms.

For an NVIDIA GPU, install the CUDA runtime packages supported by
faster-whisper:

```sh
python -m pip install nvidia-cublas-cu12 nvidia-cudnn-cu12
```

The clipper falls back to CPU when GPU acceleration is unavailable. The YuNet
face-detection model and its license are included in `models/`.
`clipper_colab.ipynb` provides a separate Google Colab workflow.

## License

Project code is available under the [MIT License](LICENSE). The YuNet model
and other third-party assets may have separate terms; see their accompanying
license and attribution files.
