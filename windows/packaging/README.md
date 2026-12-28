# Windows 0.2.0 release packaging

The release is a windowed, one-directory PyInstaller 6.22.3 build of
`windows/main.py`. It uses the original multi-resolution ICO and Windows
version resource in this directory. The original runtime safety gates remain
unchanged. The directory containing the EXE must include the full _internal
directory, and its own data directory.

Use Windows PowerShell, with all source and installed application windows closed:

```powershell
cd C:\Projects\Cinema-Ticket-Assistant
$python = ".\windows\.venv\Scripts\python.exe"
$build = "C:\Projects\Cinema-Ticket-Assistant-Builds\Release_$(Get-Date -Format yyyyMMdd_HHmmss)"
New-Item -ItemType Directory -Path $build
$install = Join-Path $env:LOCALAPPDATA "Programs\CinemaTicketAssistant-v0.2.0"
$source = Join-Path $env:LOCALAPPDATA "Programs\CinemaTicketAssistant\data"
& $python -B .\windows\packaging\build_release.py --build-root $build --install-dir $install --source-data $source
```

The first-install helper refuses an existing installation, stages the release
on the same volume, validates the two SQLite snapshots and keeps the source
files unchanged. The example copies the existing v0.1.0 installed data. To
copy the development data instead, use the explicit source path
`.\windows\data`. The v0.2.0 installation uses
an independent directory; the two data sources are never merged.
The build distribution has **no personal data**; the installation's adjacent
data directory contains both copied SQLite databases. Do not distribute that
personal installation directory to other people.

For a desktop shortcut, point to the installed CinemaTicketAssistant.exe,
use the installation directory as Start in, and use the executable icon.
Use a distinct v0.2.0 shortcut name; leave the existing v0.1.0 shortcut unchanged.

Updates are deliberately not performed by this first-install helper.
Back up both databases together with the program closed. Any future updater
must retain both files in the installed data directory. Do not delete or
replace the installation folder wholesale. The developer source path is
unchanged; changes to one database do not sync to the other.
