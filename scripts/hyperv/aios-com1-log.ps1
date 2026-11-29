#Requires -Version 5.1
# Пишет вывод COM1 ВМ (именованный канал \\.\pipe\<Name>-com1) в файл. Работает, пока не убит.
# Канал Hyper-V дуплексный: клиент открываем InOut + Asynchronous (синхронный In не получает данных).
param([string]$Name = 'aios-boot', [Parameter(Mandatory = $true)][string]$LogPath)
$errLog = "$LogPath.err"
while ($true) {
    try {
        $pipe = New-Object System.IO.Pipes.NamedPipeClientStream('.', "$Name-com1",
            [System.IO.Pipes.PipeDirection]::InOut, [System.IO.Pipes.PipeOptions]::Asynchronous)
        $pipe.Connect(5000)
        $buf = New-Object byte[] 65536
        $fs = New-Object System.IO.FileStream($LogPath, [System.IO.FileMode]::Append,
            [System.IO.FileAccess]::Write, [System.IO.FileShare]::ReadWrite)
        while ($pipe.IsConnected) {
            $t = $pipe.ReadAsync($buf, 0, $buf.Length)
            while (-not $t.Wait(1000)) { }
            if ($t.Result -le 0) { break }
            $fs.Write($buf, 0, $t.Result); $fs.Flush()
        }
        $fs.Close(); $pipe.Dispose()
    } catch {
        Add-Content -Path $errLog -Value ("{0:s} {1}" -f (Get-Date), $_.Exception.Message)
        Start-Sleep -Seconds 2
    }
}
