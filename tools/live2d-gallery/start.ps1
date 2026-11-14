param([int]$Port = 8099)

# 启动画廊的本地静态服务器。仓库根目录作为服务器根，页面里的
# shell/vendor/cubism 运行库与 models 目录才读得到。
$gallery = $PSScriptRoot
python (Join-Path $gallery 'serve.py') --port $Port
