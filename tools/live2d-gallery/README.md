# Live2D 模型画廊

用来在本地逐个查看 Live2D 模型，挑选出适合放进项目的那一个。页面本身是静态文件，
模型与运行库都从本机读取。

## 两种模型分开放

Cubism 2 与 Cubism 3 及以上是两套互不兼容的文件格式，运行库也不通用，画廊把两者分开：

| 目录 | 格式 | 入口文件 | 运行库 |
| --- | --- | --- | --- |
| models/cubism2 | Cubism 2 | *.model.json + .moc | assets/runtime/live2d.js |
| models/cubism3 | Cubism 3 / 4 / 5 | *.model3.json + .moc3 | shell/vendor/cubism（Cubism 5-r.5） |

Cubism 2 的模型只能用 Cubism 2 运行库打开，放进使用 Cubism 5 的项目里不会被读取。

## 准备模型

    python tools/live2d-gallery/scripts/fetch_sources.py

脚本会下载并整理下面几处内容到 models 目录：

- imuncle/live2d：整理好的 Cubism 2 模型，另有 live2d_3 目录下的 Cubism 3 模型
- Live2D/CubismWebSamples：官方示例模型（Haru、Hiyori、Mao、Mark、Natori、Ren、Rice、Wanko）
- Eikanya/Live2d-model：按目录取出的一部分模型

已经下载的内容会跳过，可以重复执行。Eikanya 的来源里有 Sacred Sword 与 VenusScramble
两个成人向游戏的资源，不要它们就加 --skip-adult。整理出来的规模：Cubism 2 约 120 套（imuncle 77 套、
Eikanya 43 套），Cubism 3 及以上 55 套（imuncle 的碧蓝航线资源 40 套、Live2D 官方示例 8 套、
Eikanya 的 Fox Hime Zero 与 Senko 6 套、本仓库自带 1 套），合计约 740 MB。

Eikanya 的提取资源里有两类布局要摆正：18 个都叫 live2d 的同名目录（按相对路径命名，
不再互相覆盖），以及配置里写成 res/angella.moc 而配置本身位于 res 目录的模型
（连上一级一起复制，并把配置放到复制根，运行库才解析得到文件）。

只取其中一部分时加 --skip，例如：

    python tools/live2d-gallery/scripts/fetch_sources.py --skip eikanya

整理完生成清单：

    python tools/live2d-gallery/scripts/scan_models.py

改了 models 目录的内容之后要重新跑一次，页面读的是 models/manifest.json。

## 逐个检查模型能否加载

生成清单之后可以让浏览器把每个模型都打开一次，把打不开的记下来：

    node tools/live2d-gallery/scripts/check_models.mjs --base http://127.0.0.1:8099

结果写进 models/health.json，再跑一次 scan_models.py，页面就会给打不开的模型加上标记，
并且可以用「隐藏加载失败的」把它们滤掉。检查需要 playwright 与 Node，脚本会先去
shell/node_modules 里找 playwright，也可以 --only cubism3 只查一类。

Cubism 2 与 Cubism 3 的判定方式不同：Cubism 3 及以上统计画出来的帧数，帧数一直停在 0
就是没画出来；Cubism 2 的运行库把失败留在控制台与网络请求里，所以看 4xx 响应与页面报错。
只跑一部分（--only、--limit、--only-failed）时结果按 id 并进已有的 health.json，
不会把其余模型的记录删掉。

## 打开画廊

    powershell -ExecutionPolicy Bypass -File tools/live2d-gallery/start.ps1

或者自己起一个：

    python tools/live2d-gallery/serve.py --port 8099
    # 浏览器打开 http://127.0.0.1:8099/tools/live2d-gallery/

服务器必须从仓库根目录起，因为页面要读 shell/vendor/cubism 与 shell/public/vendor/cubism。
不要用 file:// 直接打开页面：浏览器会拒绝加载模块与模型文件。

## 页面里能看到什么

清单里的每个模型都记录了形式、来源、占用的磁盘空间、入口文件、动作分组与表情。
一份读不出来的动作文件不会让整张模型消失：模型照常显示，读不出来的那几份在预览画面
左下角逐条列出，列表里标成「动作文件有问题」；项目真正会用到的那几个动作是否可用，
按这份清单判断。
跑过 check_models.mjs 之后还会带上加载检查的结论：打不开的模型在列表里有红色标记，
右侧写出具体原因（例如配置引用的 physics.json 或某张贴图在提取资源里根本没有）。
2026-11-14 对 175 个模型跑过一遍，2 个打不开，15 个有读不出来的动作文件。

Cubism 3 及以上的预览优先申请 WebGL2 上下文，官方的 Ren 需要 WebGL2 才能拷贝蒙版缓冲；
项目现在的渲染器只开 WebGL1，所以画廊的判断比项目宽松，某些模型在画廊能加载、
放进项目还要换到 WebGL2。模型启动时若把画面全部隐藏，画廊会把隐藏部分一起量进画面，
等动作播放出来自然就露出来。

## 页面操作

- 左侧按类型与来源分组，可搜索、可只看收藏
- 选中模型后中间显示，下面一栏是这套模型的动作、表情、服装和授权说明
- Cubism 2 的服装在 select 里切换，Cubism 3 的动作与表情点按钮播放
- 方向键上下换模型，回车播放一个动作，F 键收藏，收藏存在浏览器本地

## 授权说明

页面里标的授权说明来自模型所在仓库本身，只对仓库的说法负责：

- Live2D 官方示例模型适用 Free Material License，商用前要自己确认条款
- imuncle/live2d 与 Eikanya/Live2d-model 的模型多数提取自游戏客户端，仓库没有给出授权，
  本地预览之外的使用需要自己解决授权

## 目录

    assets/app.js        画廊页面逻辑
    assets/cubism2.*     Cubism 2 预览页，用 assets/runtime/live2d.js
    assets/cubism5.*     Cubism 3 及以上预览页，用 shell/vendor/cubism
    scripts/             收集与扫描脚本
    serve.py             本地服务器
    .sources/            下载缓存，可以删掉重下
