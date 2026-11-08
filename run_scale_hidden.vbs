' Start the integer scaler with no console window.
' To stop it: Task Manager -> end "python.exe" (mzscale.py), or run stop_scale.bat
Option Explicit
Dim ws, fso, here, py, cmd
Set ws = CreateObject("Wscript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
here = fso.GetParentFolderName(WScript.ScriptFullName)
py = "C:\Users\wknet\.workbuddy\binaries\python\envs\default\Scripts\python.exe"
If Not fso.FileExists(py) Then py = "python"
cmd = """" & py & """ """ & here & "\tools\mzscale.py"" run"
ws.Run cmd, 0, False
