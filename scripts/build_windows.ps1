$ErrorActionPreference = 'Stop'
Set-Location (Split-Path -Parent $PSScriptRoot)
if (Test-Path 'dist/CreatorFill') { throw 'Existing dist/CreatorFill found. Preserve it and build in a fresh source directory.' }
if ($env:OS -ne 'Windows_NT') { throw 'Build this executable on Windows 10/11 x64.' }
py -3.12 -m venv .venv-win
if ($LASTEXITCODE -ne 0) { throw 'Install Python 3.12 x64 from python.org first.' }
$python = Join-Path $PWD '.venv-win\Scripts\python.exe'
& $python -c "import platform,sys; assert sys.platform == 'win32' and platform.machine().lower() in ('amd64', 'x86_64'), 'Windows x64 Python required'"
if ($LASTEXITCODE -ne 0) { throw 'Windows x64 Python required.' }
& $python -m pip install -r requirements-windows.txt
if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed.' }
& $python -m unittest discover -s tests -v
if ($LASTEXITCODE -ne 0) { throw 'Tests failed.' }
& $python -m PyInstaller --noconfirm --clean --windowed --onedir --name CreatorFill --collect-all playwright --hidden-import win32com.client --hidden-import pythoncom --add-data 'config;config' main.py
if ($LASTEXITCODE -ne 0) { throw 'Packaging failed.' }
$exe = Join-Path $PWD 'dist/CreatorFill/CreatorFill.exe'
$report = Join-Path $PWD 'dist/selftest.json'
$process = Start-Process -FilePath $exe -ArgumentList @('--self-test', ('"' + $report + '"')) -PassThru
if (-not $process.WaitForExit(120000)) { $process.Kill(); throw 'Packaged EXE self-test timed out.' }
if ($process.ExitCode -ne 0 -or -not (Test-Path $report)) { throw 'Packaged EXE self-test failed.' }
$result = Get-Content $report -Raw -Encoding UTF8 | ConvertFrom-Json
if (-not $result.ok -or $result.system -ne 'Windows') { throw 'EXE verification did not pass on Windows.' }
Copy-Item $report dist/CreatorFill/自检报告.json
Copy-Item README.md dist\CreatorFill\使用说明.md
Copy-Item -Recurse docs dist\CreatorFill\docs -Force
Compress-Archive -Path dist\CreatorFill -DestinationPath dist\CreatorFill-Windows-x64.zip -Force
(Get-FileHash dist/CreatorFill-Windows-x64.zip -Algorithm SHA256).Hash.ToLower() + '  CreatorFill-Windows-x64.zip' | Set-Content dist/SHA256SUMS.txt -Encoding ascii
Write-Host 'Build finished. See dist\CreatorFill\CreatorFill.exe. Windows acceptance checks are still required.'
