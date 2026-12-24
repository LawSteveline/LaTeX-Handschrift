@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Bitte zuerst die Python-Umgebung .venv einrichten.
  pause
  exit /b 1
)
.venv\Scripts\python.exe -m PyInstaller --noconfirm --clean --onedir --windowed --name Formelblatt --add-data "%~dp0vendor\mathlive;vendor\mathlive" --distpath dist --workpath build\pyinstaller --specpath build main.py
if errorlevel 1 (
  echo EXE-Erstellung fehlgeschlagen. Bitte PyInstaller in .venv installieren.
  pause
  exit /b 1
)
echo Fertig: dist\Formelblatt\Formelblatt.exe
pause
