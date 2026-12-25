Option Explicit
Dim fso, shell, baseDir, pyw, scriptPath, cmd
Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")
baseDir = fso.GetParentFolderName(WScript.ScriptFullName)
pyw = baseDir & "\.venv\Scripts\pythonw.exe"
If Not fso.FileExists(pyw) Then
    pyw = "pythonw.exe"
End If
scriptPath = baseDir & "\src\silent_runner.py"
cmd = Chr(34) & pyw & Chr(34) & " " & Chr(34) & scriptPath & Chr(34) & " start"
shell.Run cmd, 0, False
