@echo off
cd /d "%~dp0"
echo === ViralShorts setup ===
where ffmpeg >nul 2>nul || (echo ffmpeg not found. Install with: winget install Gyan.FFmpeg & pause & exit /b 1)
where deno >nul 2>nul || (
  echo Installing Deno - yt-dlp needs it to download full-quality YouTube formats...
  winget install --id DenoLand.Deno -e --accept-source-agreements --accept-package-agreements
)
if not exist .venv (
  python -m venv .venv || (echo Python 3.10+ is required. & pause & exit /b 1)
)
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip
pip install -r requirements.txt
echo Installing CUDA libraries for GPU transcription (NVIDIA only)...
pip install nvidia-cublas-cu12 "nvidia-cudnn-cu12>=9,<10"
if not exist .env copy .env.example .env >nul
echo.
echo Setup done. Open .env and paste your Gemini API key (https://aistudio.google.com/apikey)
pause
