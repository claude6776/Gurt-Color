; Installs the Resolve effect to the standard OpenFX folder, which Resolve scans on start.
!macro customInstall
  SetOverwrite try
  ClearErrors
  CreateDirectory "$COMMONFILES64\OFX\Plugins\GurtColor.ofx.bundle\Contents\Win64"
  CopyFiles /SILENT "$INSTDIR\resources\GurtColor.ofx.bundle\Contents\Win64\GurtColor.ofx" "$COMMONFILES64\OFX\Plugins\GurtColor.ofx.bundle\Contents\Win64\GurtColor.ofx"
  ${If} ${Errors}
    MessageBox MB_OK|MB_ICONEXCLAMATION "Gurt Color is installed, but the Resolve effect couldn't be updated. Close DaVinci Resolve and run this installer again." /SD IDOK
  ${EndIf}
!macroend
!macro customUnInstall
  ${ifNot} ${isUpdated}
    RMDir /r "$COMMONFILES64\OFX\Plugins\GurtColor.ofx.bundle"
  ${endIf}
!macroend
