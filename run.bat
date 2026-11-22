@echo off
cd /d "%~dp0"
if not exist .venv (echo Run setup.bat first. & pause & exit /b 1)
set "URL="
echo Paste a YouTube/Facebook link or video file path,
set /p URL=or type F to find videos going viral on YouTube right now:
if not defined URL (echo Nothing entered. & pause & exit /b 1)
rem Strip any quotes you pasted (e.g. from "Copy as path"); they are added back below.
set "URL=%URL:"=%"
set "MODE="
set /p MODE=Press Enter to find the best clips, or type W to convert the WHOLE video (no clipping):
set "EXTRA="
if /i "%MODE%"=="W" set "EXTRA=--whole"
set "N="
set /p N=Niche - Enter = auto-detect, or type gaming / podcast / sports / comedy / education / news / cooking / fitness / tech / motivation / vlog / music:
if defined N set "EXTRA=%EXTRA% --niche %N%"
if /i "%URL%"=="F" goto find
.venv\Scripts\python.exe main.py "%URL%" %EXTRA% %*
goto done

:find
set "Q="
set /p Q=Search YouTube for any topic (e.g. GTA 6 funny moments, podcast clips, cooking hacks):
if not defined Q (echo Nothing entered. & pause & exit /b 1)
set "Q=%Q:"=%"
set "P="
set /p P=Uploaded within: Enter = this week, or type today / month:
if /i "%P%"=="today" (set "P=today") else if /i "%P%"=="month" (set "P=month") else if /i "%P%"=="hour" (set "P=hour") else if /i "%P%"=="year" (set "P=year") else set "P=week"
.venv\Scripts\python.exe main.py --find "%Q%" --period %P% %EXTRA% %*

:done
echo.
echo Clips are in %~dp0output
pause
