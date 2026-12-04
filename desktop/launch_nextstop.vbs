Set WshShell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
desktopDir = fso.GetParentFolderName(WScript.ScriptFullName)
rootDir = fso.GetParentFolderName(desktopDir)
WshShell.CurrentDirectory = desktopDir

electronExe = desktopDir & "\node_modules\electron\dist\electron.exe"
packedExe = desktopDir & "\dist\win-unpacked\Job-auto.exe"

If fso.FileExists(electronExe) Then
    WshShell.Run """" & electronExe & """ """ & desktopDir & """", 0, False
ElseIf fso.FileExists(packedExe) Then
    WshShell.Run """" & packedExe & """", 1, False
Else
    WshShell.CurrentDirectory = rootDir
    WshShell.Run """" & rootDir & "\start.bat""", 1, False
End If
