# Нужны права «Администраторы Hyper-V» (или администратор).
#Requires -Version 5.1
<#
.SYNOPSIS
  Создать (или пересоздать) ВМ Hyper-V «aios-boot» с загрузочным диском ИИ-ОС
  (ядро Linux 6.18 EFI stub + встроенный initramfs, без дистрибутива).
.DESCRIPTION
  Gen2, Secure Boot ВЫКЛ (ядро не подписано), статическая память, Default Switch,
  автоматические checkpoints выкл, COM1 -> именованный канал \\.\pipe\aios-boot-com1
  (лог консоли ядра и aiosd). Диск собирается scripts/build-image/build-all.sh.
  Другие ВМ скрипт не трогает. По умолчанию ВМ не запускается (-Start для запуска).
.EXAMPLE
  .\new-aios-boot-vm.ps1 -VhdxSource D:\aios\images\aios-boot.vhdx -Start
#>
param(
    [string]$Name = 'aios-boot',
    [Parameter(Mandatory = $true)][string]$VhdxSource,
    [string]$VmPath = 'D:\aios\vm',
    [int64]$MemoryBytes = 4GB,   # 3 ГБ хватает, но 1.7B с ctx 8192 тогда упирается в page cache (4.5 ток/с против 7-9)
    [int]$CpuCount = 4,
    [string]$SwitchName = 'Default Switch',
    [switch]$Replace,
    [switch]$Start
)
$ErrorActionPreference = 'Stop'

$existing = Get-VM -Name $Name -ErrorAction SilentlyContinue
if ($existing) {
    if (-not $Replace) { throw "ВМ $Name уже существует. Укажите -Replace, чтобы пересоздать её (удаляется только ВМ $Name и её папка)." }
    if ($existing.State -ne 'Off') { Stop-VM -Name $Name -TurnOff -Force }
    Remove-VM -Name $Name -Force
    Remove-Item -Recurse -Force (Join-Path $VmPath $Name) -ErrorAction SilentlyContinue
}

# Память хоста: оставляем не меньше 8 ГБ свободными
$freeBytes = (Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory * 1KB
if ($freeBytes - $MemoryBytes -lt 8GB) {
    Write-Warning ("После запуска у хоста останется {0:N1} ГБ свободной памяти (< 8 ГБ)." -f (($freeBytes - $MemoryBytes) / 1GB))
}

$dir = Join-Path $VmPath $Name
New-Item -ItemType Directory -Force -Path $dir | Out-Null
$vhdx = Join-Path $dir "$Name.vhdx"
Copy-Item -Path $VhdxSource -Destination $vhdx -Force

New-VM -Name $Name -Generation 2 -MemoryStartupBytes $MemoryBytes -Path $VmPath -VHDPath $vhdx -SwitchName $SwitchName | Out-Null
Set-VMMemory -VMName $Name -DynamicMemoryEnabled $false
Set-VMProcessor -VMName $Name -Count $CpuCount
Set-VMFirmware -VMName $Name -EnableSecureBoot Off -FirstBootDevice (Get-VMHardDiskDrive -VMName $Name)
Set-VM -Name $Name -AutomaticCheckpointsEnabled $false -CheckpointType Standard -AutomaticStopAction ShutDown -AutomaticStartAction Nothing
Set-VMComPort -VMName $Name -Number 1 -Path "\\.\pipe\$Name-com1"
Enable-VMIntegrationService -VMName $Name -Name 'Guest Service Interface' -ErrorAction SilentlyContinue

Get-VM -Name $Name | Select-Object Name, State, Generation, ProcessorCount, MemoryStartup, Path | Format-List
if ($Start) { Start-VM -Name $Name; Write-Host "ВМ $Name запущена. Лог консоли: aios-boot-tools.ps1 (Start-AiosSerialLog)." }
