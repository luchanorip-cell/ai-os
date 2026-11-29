#Requires -Version 5.1
<#
.SYNOPSIS
    Создаёт (но не запускает) тестовую ВМ ИИ-ОС в Hyper-V.

.DESCRIPTION
    Generation 2, диск VHDX, ISO в DVD, Secure Boot с шаблоном
    MicrosoftUEFICertificateAuthority (для типичного Linux).
    По умолчанию: статическая память и вложенная виртуализация
    (Set-VMProcessor -ExposeVirtualizationExtensions), потому что
    Dynamic Memory и ExposeVirtualizationExtensions в Hyper-V несовместимы.

    Скрипт не вызывает Start-VM и не ставит гостевую ОС.

.PARAMETER Name
    Имя ВМ (обязательно).

.PARAMETER MemoryBytes
    Статическая память (и startup RAM). По умолчанию 8GB.

.PARAMETER CpuCount
    Число виртуальных процессоров. По умолчанию 4.

.PARAMETER DiskSizeBytes
    Ёмкость нового VHDX. По умолчанию 80GB.

.PARAMETER IsoPath
    Путь к установочному ISO Linux (обязательно, файл должен существовать).

.PARAMETER VhdPath
    Куда положить VHDX. По умолчанию: каталог дисков Hyper-V \ <Name>.vhdx.

.PARAMETER VmPath
    Каталог для конфигурации и файлов состояния ВМ (New-VM -Path). По умолчанию —
    каталог ВМ хоста Hyper-V (обычно на C:). Если системный диск тесный, задайте
    явно: файлы состояния/контрольных точек могут быть порядка размера RAM ВМ.

.PARAMETER ExtraIsoPath
    Необязательный второй ISO (второй DVD-привод), например cidata-ISO для
    автоустановки Ubuntu. Загрузочным остаётся первый привод с -IsoPath.

.PARAMETER SwitchName
    Виртуальный коммутатор. По умолчанию "Default Switch".

.PARAMETER DynamicMemory
    Включить динамическую память. Несовместимо с вложенной виртуализацией:
    если этот флаг задан, вложенность будет выключена.

.PARAMETER NoNestedVirtualization
    Не выставлять ExposeVirtualizationExtensions (вложенный QEMU в госте
    не заработает).

#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [ValidatePattern('^[A-Za-z0-9][A-Za-z0-9._-]{0,62}$')]
    [string]$Name,

    [ValidateRange(1GB, 1TB)]
    [long]$MemoryBytes = 8GB,

    [ValidateRange(1, 64)]
    [int]$CpuCount = 4,

    [ValidateRange(10GB, 64TB)]
    [long]$DiskSizeBytes = 80GB,

    [Parameter(Mandatory = $true)]
    [string]$IsoPath,

    [string]$VhdPath,

    [string]$VmPath,

    [string]$ExtraIsoPath,

    [string]$SwitchName = "Default Switch",

    [switch]$DynamicMemory,

    [switch]$NoNestedVirtualization
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

function Write-Info([string]$Message) {
    Write-Host $Message
}

if (-not (Get-Module -ListAvailable -Name Hyper-V)) {
    throw "Модуль Hyper-V не найден. Включите компонент Hyper-V и откройте PowerShell от имени администратора."
}
Import-Module Hyper-V -ErrorAction Stop

$iso = $IsoPath
if (-not [System.IO.Path]::IsPathRooted($iso)) {
    $iso = [System.IO.Path]::GetFullPath((Join-Path (Get-Location) $iso))
}
if (-not (Test-Path -LiteralPath $iso -PathType Leaf)) {
    throw "ISO не найден: $iso"
}
if ([System.IO.Path]::GetExtension($iso) -notin @(".iso", ".ISO")) {
    throw "IsoPath должен указывать на файл .iso: $iso"
}

$extraIso = $null
if ($ExtraIsoPath) {
    $extraIso = $ExtraIsoPath
    if (-not [System.IO.Path]::IsPathRooted($extraIso)) {
        $extraIso = [System.IO.Path]::GetFullPath((Join-Path (Get-Location) $extraIso))
    }
    if (-not (Test-Path -LiteralPath $extraIso -PathType Leaf)) {
        throw "Дополнительный ISO не найден: $extraIso"
    }
}

$nested = -not $NoNestedVirtualization.IsPresent
if ($DynamicMemory.IsPresent -and $nested) {
    throw @"
Динамическая память Hyper-V несовместима с вложенной виртуализацией
(ExposeVirtualizationExtensions). Для QEMU-лаборатории ИИ-ОС оставьте
статическую память (не передавайте -DynamicMemory) либо явно задайте
-NoNestedVirtualization вместе с -DynamicMemory.
"@
}

if (Get-VM -Name $Name -ErrorAction SilentlyContinue) {
    throw "ВМ '$Name' уже существует. Удалите её вручную (Remove-VM) и повторите; скрипт не перезаписывает ВМ и не запускает её."
}

if (-not $VhdPath) {
    $vmHost = Get-VMHost
    $VhdPath = Join-Path $vmHost.VirtualHardDiskPath "$Name.vhdx"
}
if (-not [System.IO.Path]::IsPathRooted($VhdPath)) {
    $VhdPath = [System.IO.Path]::GetFullPath((Join-Path (Get-Location) $VhdPath))
}
if (Test-Path -LiteralPath $VhdPath) {
    throw "Файл диска уже есть: $VhdPath. Удалите его вручную или укажите другой -VhdPath."
}

$switch = Get-VMSwitch -Name $SwitchName -ErrorAction SilentlyContinue
if (-not $switch) {
    $available = (Get-VMSwitch | ForEach-Object { $_.Name }) -join ", "
    throw "Коммутатор '$SwitchName' не найден. Доступны: $available"
}

Write-Info "Создание VHDX $VhdPath ($DiskSizeBytes байт, динамически расширяемый файл)..."
$dir = Split-Path -Parent $VhdPath
if ($dir -and -not (Test-Path -LiteralPath $dir)) {
    New-Item -ItemType Directory -Path $dir | Out-Null
}
New-VHD -Path $VhdPath -SizeBytes $DiskSizeBytes -Dynamic | Out-Null

Write-Info "Создание ВМ '$Name' (Generation 2)..."
# New-VM с -MemoryStartupBytes задаёт стартовый объём; ВМ не запускаем.
$newVmArgs = @{
    Name               = $Name
    Generation         = 2
    MemoryStartupBytes = $MemoryBytes
    VHDPath            = $VhdPath
    SwitchName         = $SwitchName
}
if ($VmPath) {
    if (-not (Test-Path -LiteralPath $VmPath)) {
        New-Item -ItemType Directory -Path $VmPath | Out-Null
    }
    $newVmArgs["Path"] = $VmPath
}
$vm = New-VM @newVmArgs

try {
    Set-VM -Name $Name -AutomaticStartAction Nothing -AutomaticStopAction ShutDown -Notes "ИИ-ОС test VM. Created by scripts/hyperv/new-aios-vm.ps1 (no Start-VM)."
    Set-VMProcessor -VMName $Name -Count $CpuCount
    if ($nested) {
        Set-VMProcessor -VMName $Name -ExposeVirtualizationExtensions $true
        Write-Info "Вложенная виртуализация включена (ExposeVirtualizationExtensions)."
    }

    if ($DynamicMemory.IsPresent) {
        Set-VMMemory -VMName $Name -DynamicMemoryEnabled $true -StartupBytes $MemoryBytes -MinimumBytes ([math]::Max(1GB, [int64]($MemoryBytes / 2))) -MaximumBytes $MemoryBytes
        Write-Info "Динамическая память включена (вложенность при этом выключена)."
    }
    else {
        Set-VMMemory -VMName $Name -DynamicMemoryEnabled $false -StartupBytes $MemoryBytes
    }

    Set-VMFirmware -VMName $Name -EnableSecureBoot On -SecureBootTemplate "MicrosoftUEFICertificateAuthority"

    $dvd = Get-VMDvdDrive -VMName $Name -ErrorAction SilentlyContinue
    if ($dvd) {
        Set-VMDvdDrive -VMName $Name -Path $iso
    }
    else {
        Add-VMDvdDrive -VMName $Name -Path $iso
    }
    $dvd = Get-VMDvdDrive -VMName $Name | Select-Object -First 1
    if ($dvd) {
        Set-VMFirmware -VMName $Name -FirstBootDevice $dvd
    }
    if ($extraIso) {
        Add-VMDvdDrive -VMName $Name -Path $extraIso
    }
}
catch {
    Write-Warning "Конфигурация не завершена, откатываю ВМ и диск: $_"
    Remove-VM -Name $Name -Force -ErrorAction SilentlyContinue
    if (Test-Path -LiteralPath $VhdPath) {
        Remove-Item -LiteralPath $VhdPath -Force -ErrorAction SilentlyContinue
    }
    throw
}

$state = (Get-VM -Name $Name).State
if ($state -ne "Off") {
    Write-Warning "Ожидалось состояние Off, сейчас $state. Скрипт не должен был запускать ВМ."
}

Write-Info ""
Write-Info "ВМ '$Name' создана и выключена (Start-VM не вызывался)."
Write-Info "  Память: $MemoryBytes байт; CPU: $CpuCount; диск: $VhdPath"
Write-Info "  ISO: $iso"
if ($extraIso) { Write-Info "  Доп. ISO: $extraIso" }
Write-Info "  Secure Boot: On, шаблон MicrosoftUEFICertificateAuthority"
Write-Info "  Вложенная виртуализация: $nested; Dynamic Memory: $($DynamicMemory.IsPresent)"
Write-Info "Дальше: включите ВМ в Hyper-V Manager или командой Start-VM -Name '$Name' и установите Linux (корень на btrfs)."
