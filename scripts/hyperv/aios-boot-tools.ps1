#Requires -Version 5.1
# Вспомогательные функции для ВМ aios-boot: лог COM1 и скриншот экрана ВМ.
#   . .\aios-boot-tools.ps1
#   Start-AiosSerialLog -Name aios-boot -LogPath D:\aios\vm\aios-boot\com1.log   # фоновый процесс
#   Save-AiosScreenshot -Name aios-boot -Path D:\aios\vm\aios-boot\screen.png
#   Get-AiosIp -Name aios-boot
#   Send-AiosText -Name aios-boot -Text '/status'   # набрать строку на консоли ВМ (+Enter)
#   Send-AiosKeys -Keys 0x11,0x12,0x71              # Ctrl+Alt+F2 (служебная консоль tty2)

function Start-AiosSerialLog {
    # Отдельный скрытый процесс PowerShell (переживает закрытие текущей сессии).
    param([string]$Name = 'aios-boot', [Parameter(Mandatory = $true)][string]$LogPath)
    $script = Join-Path $PSScriptRoot 'aios-com1-log.ps1'
    Start-Process -WindowStyle Hidden -FilePath powershell.exe -ArgumentList @(
        '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $script, '-Name', $Name, '-LogPath', $LogPath) -PassThru
}

function Save-AiosScreenshot {
    param([string]$Name = 'aios-boot', [Parameter(Mandatory = $true)][string]$Path, [int]$Width = 1024, [int]$Height = 768)
    Add-Type -AssemblyName System.Drawing
    $ns = 'root\virtualization\v2'
    $vm = Get-CimInstance -Namespace $ns -ClassName Msvm_ComputerSystem -Filter "ElementName='$Name'"
    $vssd = Get-CimAssociatedInstance -InputObject $vm -ResultClassName Msvm_VirtualSystemSettingData |
        Where-Object { $_.VirtualSystemType -eq 'Microsoft:Hyper-V:System:Realized' }
    $svc = Get-CimInstance -Namespace $ns -ClassName Msvm_VirtualSystemManagementService
    $r = Invoke-CimMethod -InputObject $svc -MethodName GetVirtualSystemThumbnailImage -Arguments @{
        TargetSystem = $vssd; WidthPixels = [uint16]$Width; HeightPixels = [uint16]$Height }
    if ($r.ReturnValue -ne 0) { throw "GetVirtualSystemThumbnailImage вернул $($r.ReturnValue)" }
    $bytes = [byte[]]$r.ImageData
    $bmp = New-Object System.Drawing.Bitmap($Width, $Height, [System.Drawing.Imaging.PixelFormat]::Format16bppRgb565)
    $rect = New-Object System.Drawing.Rectangle(0, 0, $Width, $Height)
    $data = $bmp.LockBits($rect, [System.Drawing.Imaging.ImageLockMode]::WriteOnly, $bmp.PixelFormat)
    [System.Runtime.InteropServices.Marshal]::Copy($bytes, 0, $data.Scan0, [Math]::Min($bytes.Length, $data.Stride * $Height))
    $bmp.UnlockBits($data)
    $bmp.Save($Path, [System.Drawing.Imaging.ImageFormat]::Png)
    $bmp.Dispose()
    Get-Item $Path
}

function Get-AiosIp {
    param([string]$Name = 'aios-boot')
    # В образе нет hv_kvp_daemon, поэтому Hyper-V не знает IP: ищем по MAC в ARP-таблице хоста.
    $mac = ((Get-VMNetworkAdapter -VMName $Name).MacAddress -replace '(..)(?!$)', '$1-').ToUpper()
    $ip = (Get-VMNetworkAdapter -VMName $Name).IPAddresses | Where-Object { $_ -match '^\d+\.\d+\.\d+\.\d+$' }
    if ($ip) { return $ip }
    Get-NetNeighbor -AddressFamily IPv4 -ErrorAction SilentlyContinue |
        Where-Object { $_.LinkLayerAddress -eq $mac -and $_.State -ne 'Unreachable' } |
        Select-Object -ExpandProperty IPAddress
}

function Send-AiosText {
    # Набрать текст на клавиатуре ВМ (Msvm_Keyboard.TypeText) и нажать Enter. Только ASCII.
    param([string]$Name = 'aios-boot', [Parameter(Mandatory = $true)][string]$Text, [switch]$NoEnter)
    $ns = 'root\virtualization\v2'
    $vm = Get-CimInstance -Namespace $ns -ClassName Msvm_ComputerSystem -Filter "ElementName='$Name'"
    $kbd = Get-CimAssociatedInstance -InputObject $vm -ResultClassName Msvm_Keyboard
    Invoke-CimMethod -InputObject $kbd -MethodName TypeText -Arguments @{ asciiText = $Text } | Out-Null
    if (-not $NoEnter) { Invoke-CimMethod -InputObject $kbd -MethodName TypeKey -Arguments @{ keyCode = [uint32]13 } | Out-Null }
}

function Send-AiosKeys {
    # Сочетание клавиш (виртуальные коды Windows): Send-AiosKeys -Keys 0x11,0x12,0x71  # Ctrl+Alt+F2
    param([string]$Name = 'aios-boot', [Parameter(Mandatory = $true)][int[]]$Keys)
    $ns = 'root\virtualization\v2'
    $vm = Get-CimInstance -Namespace $ns -ClassName Msvm_ComputerSystem -Filter "ElementName='$Name'"
    $kbd = Get-CimAssociatedInstance -InputObject $vm -ResultClassName Msvm_Keyboard
    foreach ($k in $Keys) { Invoke-CimMethod -InputObject $kbd -MethodName PressKey -Arguments @{ keyCode = [uint32]$k } | Out-Null }
    [array]::Reverse($Keys)
    foreach ($k in $Keys) { Invoke-CimMethod -InputObject $kbd -MethodName ReleaseKey -Arguments @{ keyCode = [uint32]$k } | Out-Null }
}

function Send-AiosSlow {
    # Набор по одной клавише с паузой: TypeText в tty ВМ теряет символы. Только ASCII.
    param([string]$Name = 'aios-boot', [Parameter(Mandatory = $true)][string]$Text, [int]$DelayMs = 60, [switch]$NoEnter)
    $ns = 'root\virtualization\v2'
    $vm = Get-CimInstance -Namespace $ns -ClassName Msvm_ComputerSystem -Filter "ElementName='$Name'"
    $kbd = Get-CimAssociatedInstance -InputObject $vm -ResultClassName Msvm_Keyboard
    $plain = @{ ' ' = 0x20; '-' = 0xBD; '=' = 0xBB; '[' = 0xDB; ']' = 0xDD; '\' = 0xDC; ';' = 0xBA; "'" = 0xDE
        ',' = 0xBC; '.' = 0xBE; '/' = 0xBF; '`' = 0xC0 }
    $shift = @{ '!' = 0x31; '@' = 0x32; '#' = 0x33; '$' = 0x34; '%' = 0x35; '^' = 0x36; '&' = 0x37; '*' = 0x38
        '(' = 0x39; ')' = 0x30; '_' = 0xBD; '+' = 0xBB; '{' = 0xDB; '}' = 0xDD; '|' = 0xDC; ':' = 0xBA; '"' = 0xDE
        '<' = 0xBC; '>' = 0xBE; '?' = 0xBF; '~' = 0xC0 }
    function K([uint32]$c, [bool]$s) {
        if ($s) { Invoke-CimMethod -InputObject $kbd -MethodName PressKey -Arguments @{ keyCode = [uint32]0x10 } | Out-Null }
        Invoke-CimMethod -InputObject $kbd -MethodName TypeKey -Arguments @{ keyCode = $c } | Out-Null
        if ($s) { Invoke-CimMethod -InputObject $kbd -MethodName ReleaseKey -Arguments @{ keyCode = [uint32]0x10 } | Out-Null }
        Start-Sleep -Milliseconds $DelayMs
    }
    foreach ($ch in $Text.ToCharArray()) {
        $c = [string]$ch
        if ($c -cmatch '^[a-z]$') { K ([int][char]$c.ToUpper()) $false }
        elseif ($c -cmatch '^[A-Z]$') { K ([int][char]$c) $true }
        elseif ($c -match '^[0-9]$') { K ([int][char]$c) $false }
        elseif ($plain.ContainsKey($c)) { K $plain[$c] $false }
        elseif ($shift.ContainsKey($c)) { K $shift[$c] $true }
        else { throw "символ не поддерживается: $c" }
    }
    if (-not $NoEnter) { K 13 $false }
}
