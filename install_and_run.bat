@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>nul
if %errorlevel%==0 (set PY=py -3) else (set PY=python)
%PY% -c "import sys; assert sys.version_info >= (3,11), 'Python 3.11 or newer is required'" || (echo Python 3.11 or newer is required.& pause & exit /b 1)
%PY% -m venv .venv
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip
pip install -r requirements.txt
python app.py
pause
