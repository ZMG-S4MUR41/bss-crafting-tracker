param([string]$Image = "", [string]$Capture = "", [string]$List = "", [string]$Crops = "", [switch]$Serve)
$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName System.Runtime.WindowsRuntime
if ($Capture) {
    Add-Type -AssemblyName System.Windows.Forms, System.Drawing
    Add-Type -Namespace W -Name Dpi -MemberDefinition '[DllImport("user32.dll")] public static extern bool SetProcessDPIAware();'
    [void][W.Dpi]::SetProcessDPIAware()
    $b = [System.Windows.Forms.SystemInformation]::VirtualScreen
    $shot = New-Object System.Drawing.Bitmap $b.Width, $b.Height
    $g = [System.Drawing.Graphics]::FromImage($shot)
    $g.CopyFromScreen($b.Left, $b.Top, 0, 0, $shot.Size)
    $shot.Save($Capture, [System.Drawing.Imaging.ImageFormat]::Png)
    $g.Dispose(); $shot.Dispose()
    $Image = $Capture
}
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics, ContentType = WindowsRuntime]
$asTask = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' } | Select-Object -First 1
function Await($op, [Type]$type) {
    $task = $asTask.MakeGenericMethod($type).Invoke($null, @($op)); [void]$task.Wait(); $task.Result }
function Read-Text([string]$path) {
    $file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($path)) ([Windows.Storage.StorageFile])
    $stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
    $dec = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
    $w = $dec.PixelWidth; $h = $dec.PixelHeight
    $scale = [Math]::Min(2.0, [Windows.Media.Ocr.OcrEngine]::MaxImageDimension / [double][Math]::Max($w, $h))
    $t = New-Object Windows.Graphics.Imaging.BitmapTransform
    $t.ScaledWidth = [uint32][Math]::Floor($w * $scale); $t.ScaledHeight = [uint32][Math]::Floor($h * $scale)
    $t.InterpolationMode = [Windows.Graphics.Imaging.BitmapInterpolationMode]::Fant
    $bmp = Await ($dec.GetSoftwareBitmapAsync([Windows.Graphics.Imaging.BitmapPixelFormat]::Bgra8,
        [Windows.Graphics.Imaging.BitmapAlphaMode]::Premultiplied, $t,
        [Windows.Graphics.Imaging.ExifOrientationMode]::IgnoreExifOrientation,
        [Windows.Graphics.Imaging.ColorManagementMode]::DoNotColorManage)) ([Windows.Graphics.Imaging.SoftwareBitmap])
    $res = Await ($engine.RecognizeAsync($bmp)) ([Windows.Media.Ocr.OcrResult])
    $stream.Dispose()
    @(foreach ($l in $res.Lines) {
        $words = @(foreach ($wd in $l.Words) { $r = $wd.BoundingRect
            [ordered]@{ t = $wd.Text; x = [int]($r.X / $scale); y = [int]($r.Y / $scale);
                        w = [int]($r.Width / $scale); h = [int]($r.Height / $scale) } })
        [ordered]@{ text = $l.Text; words = $words } })
}
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if ($null -eq $engine) { throw "Windows has no OCR language installed." }
# Extra passes: keep only bright pixels (white game text) as black text on white
Add-Type -AssemblyName System.Drawing
function Save-Mask([string]$path, [single]$level, [string]$out, [switch]$Dark) {
    $src = [System.Drawing.Image]::FromFile($path)
    $w = $src.Width; $h = $src.Height
    $mask = New-Object System.Drawing.Bitmap $w, $h
    $g = [System.Drawing.Graphics]::FromImage($mask)
    $attr = New-Object System.Drawing.Imaging.ImageAttributes
    if ($Dark) {  # keep dark pixels (the outline around game text) as black on white
        $inv = New-Object System.Drawing.Imaging.ColorMatrix(,[single[][]]@(
            [single[]]@(0.3,0.3,0.3,0,0), [single[]]@(0.59,0.59,0.59,0,0), [single[]]@(0.11,0.11,0.11,0,0),
            [single[]]@(0,0,0,1,0), [single[]]@(0,0,0,0,1)))
    } else {
    $inv = New-Object System.Drawing.Imaging.ColorMatrix(,[single[][]]@(
        [single[]]@(-0.3,-0.3,-0.3,0,0), [single[]]@(-0.59,-0.59,-0.59,0,0), [single[]]@(-0.11,-0.11,-0.11,0,0),
        [single[]]@(0,0,0,1,0), [single[]]@(1,1,1,0,1)))
    }
    $attr.SetColorMatrix($inv)
    $attr.SetThreshold($level)
    $g.DrawImage($src, (New-Object System.Drawing.Rectangle 0, 0, $w, $h), 0, 0, $w, $h, [System.Drawing.GraphicsUnit]::Pixel, $attr)
    $g.Dispose(); $src.Dispose()
    $mask.Save($out, [System.Drawing.Imaging.ImageFormat]::Png); $mask.Dispose()
    return @($w, $h)
}
$tmp = [System.IO.Path]::GetTempPath()
# Zoomed pass of the top-centre strip, where the honey counter sits. Coordinates are mapped back to the full image.
function Read-Top([string]$path, [int]$w, [int]$h) {
    $cx = [int]($w * 0.2); $cw = [int]($w * 0.6); $ch = [int]($h * 0.16); $zoom = 2
    $src = [System.Drawing.Image]::FromFile($path)
    $crop = New-Object System.Drawing.Bitmap ($cw * $zoom), ($ch * $zoom)
    $g = [System.Drawing.Graphics]::FromImage($crop)
    $g.InterpolationMode = [System.Drawing.Drawing2D.InterpolationMode]::HighQualityBicubic
    $g.DrawImage($src, (New-Object System.Drawing.Rectangle 0, 0, ($cw * $zoom), ($ch * $zoom)), $cx, 0, $cw, $ch, [System.Drawing.GraphicsUnit]::Pixel)
    $g.Dispose(); $src.Dispose()
    $file = Join-Path $tmp "bss_ocr_top.png"
    $crop.Save($file, [System.Drawing.Imaging.ImageFormat]::Png); $crop.Dispose()
    $null = Save-Mask $file 0.22 (Join-Path $tmp "bss_ocr_top_mask.png")
    $found = @(Read-Text $file) + @(Read-Text (Join-Path $tmp "bss_ocr_top_mask.png"))
    @(foreach ($l in $found) {
        $words = @(foreach ($wd in $l.words) {
            [ordered]@{ t = $wd.t; x = [int]($wd.x / $zoom + $cx); y = [int]($wd.y / $zoom);
                        w = [int]($wd.w / $zoom); h = [int]($wd.h / $zoom) } })
        [ordered]@{ text = $l.text; words = $words } })
}
function Read-All([string]$path) {
    $path = (Resolve-Path $path).Path
    $size = Save-Mask $path 0.22 (Join-Path $tmp "bss_ocr_mask1.png")
    $null = Save-Mask $path 0.08 (Join-Path $tmp "bss_ocr_mask2.png")
    $lines = @(Read-Text $path) + @(Read-Text (Join-Path $tmp "bss_ocr_mask1.png")) + @(Read-Text (Join-Path $tmp "bss_ocr_mask2.png"))
    $top = @()
    if ($size[0] -ge 1200) { $top = @(Read-Top $path $size[0] $size[1]) }  # whole-screen shots only
    [ordered]@{ image = $path; width = $size[0]; height = $size[1]; lines = $lines; top = $top } | ConvertTo-Json -Depth 5 -Compress
}
# Item counts sit on the item pictures as white text with a dark outline, which a whole-screen read often
# misses. Zoom into each count spot, stack the spots in one image, and read it plain and with only the
# white text kept. -Crops takes a JSON file: [{"image": path, "rects": [[x, y, w, h], ...]}, ...]
function Read-Crops($job) {
    $zoom = 4; $pad = 24; $gap = 36
    if ($job.zoom) { $zoom = [int]$job.zoom }
    $src = [System.Drawing.Image]::FromFile($job.image)
    $rects = @($job.rects)
    $maxw = 1; foreach ($r in $rects) { $maxw = [Math]::Max($maxw, [int]$r[2]) }
    $slot = 1; foreach ($r in $rects) { $slot = [Math]::Max($slot, [int]$r[3]) }
    $W = $maxw * $zoom + 2 * $pad; $H = $rects.Count * ($slot * $zoom + $gap) + 2 * $pad
    $sheet = New-Object System.Drawing.Bitmap $W, $H
    $g = [System.Drawing.Graphics]::FromImage($sheet)
    $g.Clear([System.Drawing.Color]::FromArgb(128, 128, 128))  # mid grey: blank in every mask
    $g.InterpolationMode = [System.Drawing.Drawing2D.InterpolationMode]::HighQualityBicubic
    for ($i = 0; $i -lt $rects.Count; $i++) {
        $r = $rects[$i]
        $dest = New-Object System.Drawing.Rectangle $pad, ($pad + $i * ($slot * $zoom + $gap)), ([int]$r[2] * $zoom), ([int]$r[3] * $zoom)
        $g.DrawImage($src, $dest, [int]$r[0], [int]$r[1], [int]$r[2], [int]$r[3], [System.Drawing.GraphicsUnit]::Pixel)
    }
    $g.Dispose(); $src.Dispose()
    $file = Join-Path $tmp "bss_ocr_counts.png"
    $sheet.Save($file, [System.Drawing.Imaging.ImageFormat]::Png); $sheet.Dispose()
    $variants = @($file)
    $k = 0
    foreach ($level in @(0.06, 0.10, 0.16, 0.24)) {
        $k++; $f = Join-Path $tmp "bss_ocr_counts_m$k.png"; $null = Save-Mask $file $level $f; $variants += $f }
    foreach ($level in @(0.22, 0.32)) {
        $k++; $f = Join-Path $tmp "bss_ocr_counts_m$k.png"; $null = Save-Mask $file $level $f -Dark; $variants += $f }
    $reads = @(foreach ($i in 0..($rects.Count - 1)) { ,@() })
    foreach ($f in $variants) {
        foreach ($l in @(Read-Text $f)) {
            $ws = @($l.words); if ($ws.Count -eq 0) { continue }
            $cy = ($ws[0].y + $ws[0].h / 2 - $pad) / ($slot * $zoom + $gap)
            $i = [int][Math]::Floor($cy)
            if ($i -ge 0 -and $i -lt $rects.Count) { $reads[$i] += ,(($ws | ForEach-Object { $_.t }) -join "") }
        }
    }
    [ordered]@{ image = $job.image; reads = $reads } | ConvertTo-Json -Depth 4 -Compress
}
# -Serve: stay running for the macro. Each stdin line is an image path, or JSON {"image": path, "masks": [0.22]}
# (extra bright-text passes). Each answer is one JSON line; an empty line or EOF ends the server.
function Serve-One([string]$req) {
    $path = $req; $masks = @()
    if ($req.StartsWith("{")) { $j = $req | ConvertFrom-Json; $path = $j.image; if ($j.masks) { $masks = @($j.masks) } }
    $src = [System.Drawing.Image]::FromFile($path); $w = $src.Width; $h = $src.Height; $src.Dispose()
    $lines = @(Read-Text $path)
    $k = 0
    foreach ($level in $masks) {
        $k++; $f = Join-Path $tmp "bss_ocr_serve_m$k.png"; $null = Save-Mask $path ([single]$level) $f; $lines += @(Read-Text $f) }
    [ordered]@{ image = $path; width = $w; height = $h; lines = $lines } | ConvertTo-Json -Depth 5 -Compress
}
if ($Serve) {
    [Console]::Out.WriteLine('{"ready": true}'); [Console]::Out.Flush()
    while ($true) {
        $req = [Console]::In.ReadLine()
        if ($null -eq $req -or $req.Trim() -eq "") { break }
        try { $out = Serve-One $req.Trim() }
        catch { $out = [ordered]@{ error = $_.Exception.Message } | ConvertTo-Json -Compress }
        [Console]::Out.WriteLine($out); [Console]::Out.Flush()
    }
} elseif ($Crops) {
    $jobs = Get-Content -LiteralPath $Crops -Raw -Encoding UTF8 | ConvertFrom-Json  # PowerShell 5.1: assign, then loop
    foreach ($job in $jobs) {
        [Console]::Out.WriteLine((Read-Crops $job)); [Console]::Out.Flush()
    }
} elseif ($List) {
    # One JSON line per screenshot, so the tracker can show progress
    foreach ($p in (Get-Content -LiteralPath $List -Encoding UTF8 | Where-Object { $_.Trim() })) {
        [Console]::Out.WriteLine((Read-All $p.Trim())); [Console]::Out.Flush()
    }
} else {
    Read-All $Image
}
