# 在当前 PowerShell 会话中临时配置 ima。只在收件人本机交互输入。
$ErrorActionPreference = 'Stop'
if ($env:IMA_CLIENT_ID -or $env:IMA_API_KEY -or $env:IMA_OPENAPI_CLIENTID -or $env:IMA_OPENAPI_APIKEY) {
    throw "已检测到 ima 环境变量，不覆盖。请在新终端确认要使用的身份。"
}
function Read-ImaLocalSecret([string]$Prompt) {
    $value=Read-Host $Prompt -AsSecureString
    $ptr=[Runtime.InteropServices.Marshal]::SecureStringToBSTR($value)
    try {
        $plain=[Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr).Trim()
        if (-not $plain -or $plain -match '[\r\n]') {throw "内容为空或格式不正确"}
        return $plain
    } finally {
        [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr)
        $value.Dispose()
    }
}
$id=Read-ImaLocalSecret "输入本人 Client ID"
$secret=Read-ImaLocalSecret "输入本人 API Key"
$env:IMA_OPENAPI_CLIENTID=$id
$env:IMA_OPENAPI_APIKEY=$secret
$id=$null
$secret=$null
Write-Host "已设到此终端。请仅运行信任的工具，用完关闭此终端。"
