param(
    [switch]$Unregister
)
$ErrorActionPreference = 'Stop'

function HexToBytes([string]$hex) {
    $parts = $hex -split ','
    $bytes = New-Object byte[] $parts.Length
    for ($i = 0; $i -lt $parts.Length; $i++) {
        $bytes[$i] = [Convert]::ToByte($parts[$i].Trim(), 16)
    }
    return $bytes
}

# Only H.264 and HEVC hardware encoder MFTs are registered on SM8750 (vpu35_4v.mbn).
# AV1 hardware encoding requires an external Wave6/qcav1e block absent on SM8750; VP9 has no HW encoder.
$Mfts = @(
    @{
        Name        = 'QC H264 Encode HW-MFT'
        Clsid       = '{7790EE16-08E3-426d-AADA-F96774308EA1}'
        GuidLower   = '7790ee16-08e3-426d-aada-f96774308ea1'
        DllPath     = '%SystemRoot%\System32\qcvidencarm64xmfth2648480.DLL'
        InputTypes  = '76,69,64,73,00,00,10,00,80,00,00,aa,00,38,9b,71,4e,56,31,32,00,00,10,00,80,00,00,aa,00,38,9b,71'
        OutputTypes = '76,69,64,73,00,00,10,00,80,00,00,aa,00,38,9b,71,48,32,36,34,00,00,10,00,80,00,00,aa,00,38,9b,71,76,69,64,73,00,00,10,00,80,00,00,aa,00,38,9b,71,dd,e9,0c,5d,17,98,da,49,bd,fd,f5,f5,b9,8f,18,a6'
        Attributes  = '41,46,4d,49,0c,00,00,00,c8,4f,6b,20,f9,fc,51,4c,af,e3,97,64,36,9e,33,a0,13,00,00,00,00,00,00,00,01,00,00,00,00,00,00,00,ac,66,b8,2f,78,b0,42,49,ab,6c,00,3d,05,cd,a6,74,1f,00,00,00,00,00,00,00,2c,00,00,00,88,01,00,00,cc,b0,ec,3a,5b,03,cc,4b,81,85,2b,8d,55,1e,f3,af,1f,00,00,00,00,00,00,00,12,00,00,00,b4,01,00,00,b1,c9,76,42,9d,75,f3,4b,9c,d0,0d,72,3d,13,8f,96,11,10,00,00,00,00,00,00,02,00,00,00,c6,01,00,00,11,6a,47,53,13,3f,fb,49,ac,42,ee,27,33,c9,67,41,13,00,00,00,00,00,00,00,01,00,00,00,00,00,00,00,2b,c4,21,68,a4,65,82,4e,99,bc,9a,88,20,5e,cd,0c,48,00,00,00,00,00,00,00,10,00,00,00,c8,01,00,00,15,cb,a7,88,07,7b,34,4a,91,28,e6,4c,67,03,c4,d3,13,00,00,00,00,00,00,00,07,00,00,00,00,00,00,00,f3,8c,ae,8e,4f,a4,06,43,ba,5c,bf,5d,da,24,28,18,11,10,00,00,00,00,00,00,01,00,00,00,d8,01,00,00,49,ba,ab,ce,6d,50,57,47,a6,ff,66,c1,84,98,7e,4e,48,00,00,00,00,00,00,00,10,00,00,00,d9,01,00,00,6b,6d,66,e5,22,34,b6,4e,a4,21,da,7d,b1,f8,e2,07,13,00,00,00,00,00,00,00,01,00,00,00,00,00,00,00,93,90,4b,f3,e0,05,16,4b,99,3d,3e,2a,2c,de,6a,d3,15,00,00,00,00,00,00,00,00,00,00,00,8f,03,5d,07,9a,69,1a,f8,9a,64,7d,49,8c,73,29,f8,fe,d6,ad,7a,13,00,00,00,00,00,00,00,01,00,00,00,00,00,00,00,51,00,43,00,20,00,48,00,32,00,36,00,34,00,20,00,45,00,6e,00,63,00,6f,00,64,00,65,00,20,00,48,00,57,00,2d,00,4d,00,46,00,54,00,00,00,56,00,45,00,4e,00,5f,00,51,00,43,00,4f,00,4d,00,00,00,76,69,16,ee,90,77,e3,08,6d,42,aa,da,f9,67,74,30,8e,a1,76,7d,ac,9e,f7,45,e5,87,43,bd,ee,d6,47,d7,bd,e4,2a'
    },
    @{
        Name        = 'QC HEVC Encode HW-MFT'
        Clsid       = '{5AAFFE75-4EA4-424C-89E3-4A1E3F9A570D}'
        GuidLower   = '5AAFFE75-4EA4-424C-89E3-4A1E3F9A570D'
        DllPath     = '%SystemRoot%\System32\qcvidencarm64xmfthevc8480.DLL'
        InputTypes  = '76,69,64,73,00,00,10,00,80,00,00,aa,00,38,9b,71,4e,56,31,32,00,00,10,00,80,00,00,aa,00,38,9b,71,76,69,64,73,00,00,10,00,80,00,00,aa,00,38,9b,71,50,30,31,30,00,00,10,00,80,00,00,aa,00,38,9b,71'
        OutputTypes = '76,69,64,73,00,00,10,00,80,00,00,aa,00,38,9b,71,48,45,56,43,00,00,10,00,80,00,00,aa,00,38,9b,71,76,69,64,73,00,00,10,00,80,00,00,aa,00,38,9b,71,e6,0f,fe,3c,c4,05,dc,47,9d,70,4b,db,29,59,72,0f'
        Attributes  = '41,46,4d,49,0c,00,00,00,c8,4f,6b,20,f9,fc,51,4c,af,e3,97,64,36,9e,33,a0,13,00,00,00,00,00,00,00,01,00,00,00,00,00,00,00,ac,66,b8,2f,78,b0,42,49,ab,6c,00,3d,05,cd,a6,74,1f,00,00,00,00,00,00,00,2c,00,00,00,88,01,00,00,cc,b0,ec,3a,5b,03,cc,4b,81,85,2b,8d,55,1e,f3,af,1f,00,00,00,00,00,00,00,12,00,00,00,b4,01,00,00,b1,c9,76,42,9d,75,f3,4b,9c,d0,0d,72,3d,13,8f,96,11,10,00,00,00,00,00,00,02,00,00,00,c6,01,00,00,11,6a,47,53,13,3f,fb,49,ac,42,ee,27,33,c9,67,41,13,00,00,00,00,00,00,00,01,00,00,00,00,00,00,00,2b,c4,21,68,a4,65,82,4e,99,bc,9a,88,20,5e,cd,0c,48,00,00,00,00,00,00,00,10,00,00,00,c8,01,00,00,15,cb,a7,88,07,7b,34,4a,91,28,e6,4c,67,03,c4,d3,13,00,00,00,00,00,00,00,07,00,00,00,00,00,00,00,f3,8c,ae,8e,4f,a4,06,43,ba,5c,bf,5d,da,24,28,18,11,10,00,00,00,00,00,00,01,00,00,00,d8,01,00,00,49,ba,ab,ce,6d,50,57,47,a6,ff,66,c1,84,98,7e,4e,48,00,00,00,00,00,00,00,10,00,00,00,d9,01,00,00,6b,6d,66,e5,22,34,b6,4e,a4,21,da,7d,b1,f8,e2,07,13,00,00,00,00,00,00,00,01,00,00,00,00,00,00,00,93,90,4b,f3,e0,05,16,4b,99,3d,3e,2a,2c,de,6a,d3,15,00,00,00,00,00,00,00,00,00,00,00,8f,03,5d,07,9a,69,1a,f8,9a,64,7d,49,8c,73,29,f8,fe,d6,ad,7a,13,00,00,00,00,00,00,00,01,00,00,00,00,00,00,00,51,00,43,00,20,00,48,00,45,00,56,00,43,00,20,00,45,00,6e,00,63,00,6f,00,64,00,65,00,20,00,48,00,57,00,2d,00,4d,00,46,00,54,00,00,00,56,00,45,00,4e,00,5f,00,51,00,43,00,4f,00,4d,00,00,00,76,69,75,fe,af,5a,a4,4e,4c,42,89,e3,4a,1e,3f,9a,57,0d,76,7d,ac,9e,f7,45,e5,87,43,bd,ee,d6,47,d7,bd,e4,2a'
    }
)

$CatGuid = 'f79eac7d-e545-4387-bdee-d647d7bde42a' # MFT_CATEGORY_VIDEO_ENCODER

foreach ($m in $Mfts) {
    $clsidKey = "HKLM:\SOFTWARE\Classes\CLSID\$($m.Clsid)"
    $mftKey   = "HKLM:\SOFTWARE\Classes\MediaFoundation\Transforms\$($m.GuidLower)"
    $catKey   = "HKLM:\SOFTWARE\Classes\MediaFoundation\Transforms\Categories\$CatGuid\$($m.GuidLower)"

    if ($Unregister) {
        foreach ($k in @($catKey, $mftKey, $clsidKey)) {
            if (Test-Path $k) { Remove-Item -Path $k -Recurse -Force }
        }
        Write-Host "Unregistered $($m.Name) ($($m.Clsid))"
        continue
    }

    $inprocKey = "$clsidKey\InprocServer32"
    New-Item -Path $inprocKey -Force | Out-Null
    Set-ItemProperty -Path $clsidKey -Name '(default)' -Value $m.Name -Type String
    Set-ItemProperty -Path $inprocKey -Name '(default)' -Value $m.DllPath -Type ExpandString
    Set-ItemProperty -Path $inprocKey -Name 'ThreadingModel' -Value 'Both' -Type String
    Set-ItemProperty -Path $inprocKey -Name 'Error' -Value '1' -Type String
    Set-ItemProperty -Path $inprocKey -Name 'HIGH'  -Value '0' -Type String
    Set-ItemProperty -Path $inprocKey -Name 'MED'   -Value '0' -Type String
    Set-ItemProperty -Path $inprocKey -Name 'LOW'   -Value '0' -Type String

    New-Item -Path $mftKey -Force | Out-Null
    Set-ItemProperty -Path $mftKey -Name '(default)' -Value $m.Name -Type String
    Set-ItemProperty -Path $mftKey -Name 'InputTypes'  -Value (HexToBytes $m.InputTypes)  -Type Binary
    Set-ItemProperty -Path $mftKey -Name 'OutputTypes' -Value (HexToBytes $m.OutputTypes) -Type Binary
    Set-ItemProperty -Path $mftKey -Name 'Attributes'  -Value (HexToBytes $m.Attributes)  -Type Binary
    Set-ItemProperty -Path $mftKey -Name 'MFTFlags'    -Value 4 -Type DWord

    New-Item -Path $catKey -Force | Out-Null
    Write-Host "Registered $($m.Name) ($($m.Clsid)) -> $($m.DllPath)"
}
