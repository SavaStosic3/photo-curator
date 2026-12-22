@echo off
setlocal
cd /d "%~dp0"
title Photo Curator setup
set HF_HUB_DISABLE_SYMLINKS_WARNING=1
echo.
echo   Photo Curator setup
echo   -------------------
echo   Installs everything into the .venv folder here. Nothing else on your PC changes.
echo.

rem ---- find Python 3.10-3.14 -------------------------------------------------
set "PY="
for %%V in (3.13 3.12 3.14 3.11 3.10) do (
  if not defined PY (
    py -%%V -c "import sys" >nul 2>nul && set "PY=py -%%V"
  )
)
if not defined PY (
  python -c "import sys; assert (3,10) <= sys.version_info[:2] <= (3,14)" >nul 2>nul && set "PY=python"
)
if not defined PY goto :nopython
echo   Using %PY%

rem ---- virtual environment ----------------------------------------------------
if not exist ".venv\Scripts\python.exe" (
  %PY% -m venv .venv
)
if not exist ".venv\Scripts\python.exe" goto :novenv
set "VPY=.venv\Scripts\python.exe"
"%VPY%" -m pip install --upgrade pip --quiet

rem ---- PyTorch: CUDA build for NVIDIA cards, CPU build otherwise ----------------
echo.
where nvidia-smi >nul 2>nul
if errorlevel 1 goto :cputorch

echo   NVIDIA graphics card found. Installing PyTorch with CUDA (about 3 GB, takes a while)...
"%VPY%" -m pip install --upgrade torch torchvision --index-url https://download.pytorch.org/whl/cu128
if errorlevel 1 goto :pipfail
"%VPY%" tools\check_gpu.py
if not errorlevel 1 goto :rest
echo.
echo   Trying the CUDA 12.6 build of PyTorch instead (for older cards)...
"%VPY%" -m pip install --upgrade --force-reinstall torch torchvision --index-url https://download.pytorch.org/whl/cu126
"%VPY%" tools\check_gpu.py
if not errorlevel 1 goto :rest
echo.
echo   The graphics card still isn't usable from PyTorch. Update your NVIDIA driver from
echo   https://www.nvidia.com/drivers and run setup.bat again.
echo   Photo Curator still works without it, just slower.
echo.
goto :rest

:cputorch
echo   No NVIDIA graphics card found, so the image model will run on the processor.
echo   That works fine, just slower. Installing PyTorch (about 300 MB)...
"%VPY%" -m pip install --upgrade torch torchvision --index-url https://download.pytorch.org/whl/cpu
if errorlevel 1 goto :pipfail

rem ---- the rest ----------------------------------------------------------------
:rest
echo.
echo   Installing the other parts...
"%VPY%" -m pip install -r requirements.txt
if errorlevel 1 goto :pipfail
"%VPY%" -m pip install reverse_geocoder --quiet || echo   Could not install reverse_geocoder: place names and travel folders won't work. Run setup.bat again later.
"%VPY%" -m pip install rawpy --quiet || echo   Could not install rawpy: RAW files without a JPEG copy will be skipped.

echo.
echo   Downloading the image models (about 1.7 GB, once)...
"%VPY%" -c "import open_clip; open_clip.create_model_and_transforms('ViT-L-14', pretrained='openai', force_quick_gelu=True); from photocurator import ai; ai._aesthetic_weights(); print('  Models ready.')"
if errorlevel 1 echo   The download didn't finish. Photo Curator will try again the first time it runs.

echo.
choice /c YN /m "  Put a Photo Curator shortcut on your desktop"
if errorlevel 2 goto :done
set "PC_DIR=%~dp0"
powershell -NoProfile -Command "$s=(New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath('Desktop')+'\Photo Curator.lnk'); $s.TargetPath=$env:PC_DIR+'start.bat'; $s.WorkingDirectory=$env:PC_DIR; $s.Save()"

:done
echo.
echo   All set. Double-click start.bat (or the desktop shortcut) to open Photo Curator.
echo.
pause
exit /b 0

:nopython
echo   Python 3.10 to 3.14 was not found.
echo   Install Python 3.13 from https://www.python.org/downloads/windows/
echo   (tick "Add python.exe to PATH"), or run:  winget install Python.Python.3.13
echo   Then run setup.bat again.
pause
exit /b 1

:novenv
echo   Could not create the .venv folder. Check that this folder is writable.
pause
exit /b 1

:pipfail
echo   Installing the packages failed. Check your internet connection and run setup.bat again.
pause
exit /b 1
