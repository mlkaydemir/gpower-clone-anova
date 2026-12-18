@echo off
cd /d "%~dp0\.."
echo Starting gpower-clone Web Demo at http://127.0.0.1:8000 ...
python -m demo.app
pause
