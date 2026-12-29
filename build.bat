@echo off
cd /d "%~dp0"
python -m pip install pyinstaller || goto fail
python -m PyInstaller --noconfirm --onedir --windowed --name GoWExplorer gow_tool.py || goto fail
echo Hasil ada di folder dist\GoWExplorer
exit /b 0
:fail
echo Build gagal
exit /b 1
