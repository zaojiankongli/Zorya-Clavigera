# Cubism 2 运行库

这里的 `live2d.js` 是 Live2D Cubism 2 的网页版运行库，从 imuncule/live2d 仓库的
`js/live2d.js` 原样复制，用来打开 Cubism 2 格式（`.moc` + `*.model.json`）的模型。

Cubism 2 与 Cubism 3 及以上是两套互不兼容的文件格式，运行库也不能共用：
Cubism 3 及以上的模型走 shell/vendor/cubism 里的 Cubism SDK for Web 5-r.5。
这份运行库属于 Live2D 的专有运行库，只在本地预览使用。
