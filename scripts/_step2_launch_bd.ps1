# Step 2: Launch worker agents B and D
$agents = @(
  @{Name="B"; Exe="C:\Users\RAJEEV KUMAR\AppData\Local\Programs\QwenB\Qwen.exe"; Profile="C:\Users\RAJEEV KUMAR\QwenAgentB"; Port=9223},
  @{Name="D"; Exe="C:\Users\RAJEEV KUMAR\AppData\Local\Programs\QwenD\Qwen.exe"; Profile="C:\Users\RAJEEV KUMAR\QwenAgentD"; Port=9225}
)
$flags = @(
  "--disable-background-timer-throttling",
  "--disable-renderer-backgrounding",
  "--disable-backgrounding-occluded-windows"
)
foreach ($a in $agents) {
  $argList = @("--user-data-dir=`"$($a.Profile)`"", "--remote-debugging-port=$($a.Port)") + $flags
  $p = Start-Process -FilePath $a.Exe -ArgumentList $argList -PassThru
  Write-Host ("Launched Agent {0}: PID={1} port={2} profile={3}" -f $a.Name, $p.Id, $a.Port, $a.Profile)
}
