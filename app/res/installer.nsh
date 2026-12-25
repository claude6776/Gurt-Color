; Installs the Resolve effect to the standard OpenFX folder, which Resolve scans on start.
!macro customInstall
  SetOverwrite try
  ClearErrors
  CreateDirectory "$COMMONFILES64\OFX\Plugins\GurtColor.ofx.bundle\Contents\Win64"
  CopyFiles /SILENT "$INSTDIR\resources\GurtColor.ofx.bundle\Contents\Win64\GurtColor.ofx" "$COMMONFILES64\OFX\Plugins\GurtColor.ofx.bundle\Contents\Win64\GurtColor.ofx"
  ${If} ${Errors}
    MessageBox MB_OK|MB_ICONEXCLAMATION "Gurt Color is installed, but the Resolve effect couldn't be updated. Close DaVinci Resolve and run this installer again."
  ${EndIf}
!macroend
!macro customUnInstall
  ${ifNot} ${isUpdated}
    RMDir /r "$COMMONFILES64\OFX\Plugins\GurtColor.ofx.bundle"
  ${endIf}
!macroend
; "Is it running?" by checking whether the files can be opened for writing. No PowerShell or process lists.
!macro gurtLocked FILE
  ${If} ${FileExists} "${FILE}"
    ClearErrors
    FileOpen $R8 "${FILE}" a
    ${If} ${Errors}
      StrCpy $R9 1
    ${Else}
      FileClose $R8
    ${EndIf}
  ${EndIf}
!macroend
!macro customCheckAppRunning
  !define GC_ID ${__LINE__}
  StrCpy $R7 0
  gc_check_${GC_ID}:
  StrCpy $R9 0
  !insertmacro gurtLocked "$INSTDIR\${APP_EXECUTABLE_FILENAME}"
  !insertmacro gurtLocked "$INSTDIR\resources\engine\python\python.exe"
  ${If} $R9 == 1
    ${If} $R7 < 30 ; during an update the app may still be closing
      IntOp $R7 $R7 + 1
      Sleep 500
      Goto gc_check_${GC_ID}
    ${EndIf}
    MessageBox MB_RETRYCANCEL|MB_ICONEXCLAMATION "Gurt Color is open. Close it, then click Retry." /SD IDCANCEL IDRETRY gc_check_${GC_ID}
    Quit
  ${EndIf}
  ClearErrors
  !undef GC_ID
!macroend
