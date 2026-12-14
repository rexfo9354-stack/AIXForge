# Download ACE-Step 1.5 weights for ComfyUI (ModelScope mirror, resumable).
# Usage:
#   powershell -ExecutionPolicy Bypass -File .\download_ace_step15.ps1 -Mode aio
#   powershell -ExecutionPolicy Bypass -File .\download_ace_step15.ps1 -Mode split

param(
    [ValidateSet("aio", "split")]
    [string]$Mode = "aio",
    [string]$ModelRoot = "E:\comfyUI\ComfyUI\models"
)

$ErrorActionPreference = "Stop"
$Base = "https://modelscope.cn/models/Comfy-Org/ace_step_1.5_ComfyUI_files/resolve/master"

function Get-RemoteFile {
    param(
        [Parameter(Mandatory = $true)][string]$Url,
        [Parameter(Mandatory = $true)][string]$Destination
    )

    $dir = Split-Path -Parent $Destination
    if (-not (Test-Path $dir)) {
        New-Item -ItemType Directory -Force -Path $dir | Out-Null
    }

    # Download to a .part file so ComfyUI never sees a half-written model,
    # then rename. -C - resumes the .part file after an interrupted run.
    $part = "$Destination.part"
    if (Test-Path $part) {
        try {
            $head = Invoke-WebRequest -UseBasicParsing -Method Head -Uri $Url -TimeoutSec 30
            $remote = [int64]$head.Headers["Content-Length"]
            $local = (Get-Item $part).Length
            if ($remote -gt 0 -and $local -ge $remote) {
                # Already complete on disk from an earlier run; just rename.
                Move-Item -Force -Path $part -Destination $Destination
                Write-Host "==> $Destination (already complete: {0:N2} GB)" -f ($local / 1GB)
                return
            }
        }
        catch {
            Write-Host "    head check skipped: $($_.Exception.Message)"
        }
    }

    Write-Host "==> $Destination"
    & curl.exe -L --fail --retry 5 --retry-delay 3 -C - -o $part $Url
    if ($LASTEXITCODE -ne 0) {
        throw "curl failed ($LASTEXITCODE): $Url (delete '$part' if it already holds the full file, then re-run)"
    }

    Move-Item -Force -Path $part -Destination $Destination
    $size = (Get-Item $Destination).Length
    if ($size -lt 1MB) {
        throw "Downloaded file is too small ($size bytes): $Destination"
    }
    Write-Host ("    OK: {0:N2} GB" -f ($size / 1GB))
}

if ($Mode -eq "aio") {
    Get-RemoteFile `
        -Url "$Base/checkpoints/ace_step_1.5_turbo_aio.safetensors" `
        -Destination (Join-Path $ModelRoot "checkpoints\ace_step_1.5_turbo_aio.safetensors")
}
else {
    Get-RemoteFile `
        -Url "$Base/split_files/diffusion_models/acestep_v1.5_turbo.safetensors" `
        -Destination (Join-Path $ModelRoot "diffusion_models\acestep_v1.5_turbo.safetensors")
    Get-RemoteFile `
        -Url "$Base/split_files/text_encoders/qwen_0.6b_ace15.safetensors" `
        -Destination (Join-Path $ModelRoot "text_encoders\qwen_0.6b_ace15.safetensors")
    Get-RemoteFile `
        -Url "$Base/split_files/text_encoders/qwen_1.7b_ace15.safetensors" `
        -Destination (Join-Path $ModelRoot "text_encoders\qwen_1.7b_ace15.safetensors")
    Get-RemoteFile `
        -Url "$Base/split_files/vae/ace_1.5_vae.safetensors" `
        -Destination (Join-Path $ModelRoot "vae\ace_1.5_vae.safetensors")
}

Write-Host ""
Write-Host "Done. Open http://127.0.0.1:8188/ and load:"
if ($Mode -eq "aio") {
    Write-Host "  Workflow -> Open -> ACE-Step-1.5 -> ACE-Step 1.5 AIO 30s test.json"
}
else {
    Write-Host "  Workflow -> Open -> ACE-Step-1.5 -> ACE-Step 1.5 Split (1.7B LM).json"
}
Write-Host "If the model does not appear in the dropdown, refresh the page or restart ComfyUI on port 8188."
