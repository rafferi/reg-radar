# Fixed Windows PowerShell command. Only PDF bytes arrive on stdin.
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Data.Pdf.PdfDocument, Windows.Data.Pdf, ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType=WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime]
$null = [Windows.Globalization.Language, Windows.Globalization, ContentType=WindowsRuntime]
$null = [Windows.Storage.Streams.InMemoryRandomAccessStream, Windows.Storage.Streams, ContentType=WindowsRuntime]

$methods = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1
}
$operation = $methods | Where-Object { $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' }
$action = $methods | Where-Object { $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncAction' }

function Get-WinResult($Op, [type]$ResultType) {
    $task = $operation.MakeGenericMethod($ResultType).Invoke($null, @($Op))
    $task.GetAwaiter().GetResult()
}

Add-Type -AssemblyName System.Drawing
# Check the pixels of the final digit. A superscript occupies only the top
# part of the number's rectangle. Never guess a digit from the article number.
function Get-PrintedWord($Word, $Image) {
    $value = $Word.Text
    if ($value -notmatch '^[0-9]{2,4}$') { return $value }
    $box = $Word.BoundingRect
    if ($box.Height -lt 18) { return $value }
    $right = [int]($box.X + $box.Width)
    $boundary = [int]($right - 0.72 * $box.Width / $value.Length)
    $bottom = [int]($box.Y + $box.Height)
    if ($right -gt $Image.Width -or $bottom -gt $Image.Height) { return $value }
    $lastTop = $bottom
    $lastBottom = 0
    for ($x = $boundary; $x -lt $right; $x++) {
        for ($y = [int]$box.Y; $y -lt $bottom; $y++) {
            if ($Image.GetPixel($x, $y).GetBrightness() -lt 0.55) {
                if ($y -lt $lastTop) { $lastTop = $y }
                if ($y -gt $lastBottom) { $lastBottom = $y }
            }
        }
    }
    if ($lastTop -le $box.Y + 0.12 * $box.Height -and
        $lastBottom -gt $box.Y + 0.36 * $box.Height -and
        $lastBottom -lt $box.Y + 0.72 * $box.Height) {
        $superscripts = 0x2070,0x00b9,0x00b2,0x00b3,0x2074,0x2075,0x2076,0x2077,0x2078,0x2079
        return $value.Substring(0, $value.Length - 1) + [char]$superscripts[[int]$value.Substring($value.Length - 1)]
    }
    return $value
}
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage([Windows.Globalization.Language]::new('ru'))
if ($null -eq $engine) { throw 'Russian OCR is unavailable' }
$memory = [IO.MemoryStream]::new()
[Console]::OpenStandardInput().CopyTo($memory)
$memory.Position = 0
$stream = [System.IO.WindowsRuntimeStreamExtensions]::AsRandomAccessStream($memory)
$pdf = Get-WinResult ([Windows.Data.Pdf.PdfDocument]::LoadFromStreamAsync($stream)) ([Windows.Data.Pdf.PdfDocument])
foreach ($index in $env:RADAR_OCR_PAGES.Split(',')) {
    $page = $pdf.GetPage([uint32]$index)
    $render = [Windows.Data.Pdf.PdfPageRenderOptions]::new()
    $scale = [Math]::Min(2000 / $page.Size.Width, 2900 / $page.Size.Height)
    $render.DestinationWidth = [uint32][Math]::Round($page.Size.Width * $scale)
    $render.DestinationHeight = [uint32][Math]::Round($page.Size.Height * $scale)
    if ($render.DestinationWidth -lt 1 -or $render.DestinationHeight -lt 1) { throw 'Invalid page size' }
    $buffer = [Windows.Storage.Streams.InMemoryRandomAccessStream]::new()
    $image = $null
    $bitmap = $null
    try {
        $task = $action.Invoke($null, @($page.RenderToStreamAsync($buffer,$render)))
        $null = $task.GetAwaiter().GetResult()
        $buffer.Seek(0)
        $decoder = Get-WinResult ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($buffer)) ([Windows.Graphics.Imaging.BitmapDecoder])
        $bitmap = Get-WinResult ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
        $result = Get-WinResult ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
        $buffer.Seek(0)
        $image = [Drawing.Image]::FromStream([IO.WindowsRuntimeStreamExtensions]::AsStreamForRead($buffer))
        $previous = ''
        $lines = foreach ($line in $result.Lines) {
            $words = foreach ($word in $line.Words) {
                if ($previous -match '^(стать[а-яё]+|част[а-яё]+|пункт[а-яё]*)$') {
                    Get-PrintedWord $word $image
                } else {
                    $word.Text
                }
                $previous = $word.Text
            }
            $words -join ' '
        }
        $text = [string]($lines -join [Environment]::NewLine)
        [Console]::WriteLine((ConvertTo-Json -InputObject $text -Compress))
    } finally {
        if ($null -ne $image) { $image.Dispose() }
        if ($null -ne $bitmap) { $bitmap.Dispose() }
        $buffer.Dispose()
        $page.Dispose()
    }
}
