@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    py -3.14 -m venv .venv || python -m venv .venv || exit /b 1
)
set PYTHONUTF8=1
".venv\Scripts\python.exe" -m pip install --only-binary=:all: -r requirements.txt || exit /b 1
".venv\Scripts\python.exe" -m unittest discover -s tests -v || exit /b 1
".venv\Scripts\python.exe" build.py || exit /b 1
".venv\Scripts\python.exe" tests\check_release.py || exit /b 1
echo Build and self-test completed. See dist.
