# Offline fallback for Windows with the English OCR feature installed.
param([Parameter(Mandatory=$true)][string] $ImageDirectory)
$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null=[Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]
$null=[Windows.Graphics.Imaging.BitmapDecoder,Windows.Foundation,ContentType=WindowsRuntime]
$null=[Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime]
$null=[Windows.Storage.Streams.IRandomAccessStream,Windows.Storage.Streams,ContentType=WindowsRuntime]
$bridge=[System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.IsGenericMethod -and $_.GetGenericArguments().Count -eq 1 -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -like 'IAsyncOperation*'
} | Select-Object -First 1
function Wait-RecognitionOperation($Operation,[Type]$ResultType) {
    $task=$bridge.MakeGenericMethod($ResultType).Invoke($null,@($Operation))
    return $task.GetAwaiter().GetResult()
}
$lang=[Windows.Media.Ocr.OcrEngine]::AvailableRecognizerLanguages | Where-Object { $_.LanguageTag -like 'en-*' } | Select-Object -First 1
if ($null -eq $lang) {exit 2}
$reader=[Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($lang)
foreach($image in Get-ChildItem -LiteralPath $ImageDirectory -File -Filter 'page*.png') {
    $stream=$null
    $bitmap=$null
    try {
        $source=Wait-RecognitionOperation ([Windows.Storage.StorageFile]::GetFileFromPathAsync($image.FullName)) ([Windows.Storage.StorageFile])
        $stream=Wait-RecognitionOperation ($source.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
        $decoder=Wait-RecognitionOperation ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
        $bitmap=Wait-RecognitionOperation ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
        $result=Wait-RecognitionOperation ($reader.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
        [IO.File]::WriteAllText($image.FullName+'.txt',($result.Lines.Text -join [Environment]::NewLine),[Text.Encoding]::UTF8)
    } catch { Write-Warning $_.Exception.Message }
    finally {
        if($null -ne $bitmap){$bitmap.Dispose()}
        if($null -ne $stream){$stream.Dispose()}
    }
}
