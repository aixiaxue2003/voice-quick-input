' 语音快输 —— 无窗口启动，路径按脚本所在目录解析
Set fso = CreateObject("Scripting.FileSystemObject")
Set sh  = CreateObject("WScript.Shell")
base = fso.GetParentFolderName(WScript.ScriptFullName) & "\"
sh.CurrentDirectory = base
If fso.FileExists(base & ".venv\Scripts\pythonw.exe") Then
  sh.Run """" & base & ".venv\Scripts\pythonw.exe"" """ & base & "voice_input.py""", 0, False
Else
  sh.Run """pythonw"" """ & base & "voice_input.py""", 0, False
End If
