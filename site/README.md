# TranslatedSubs 产品宣传页

当前已实现产品首屏、宣传视频、核心优势、开始使用双栏入口、多列页脚与站内知识库。首页第二屏展示 40 秒的 TranslatedSubs 产品宣传片。固定的共享背景随滚动从 GhostFibers 淡化到 Particles，粒子连续延伸到第三屏，开始使用区域平滑收束到页脚底色。标题使用 SplitText 逐字动画。React + Vite 页面独立于 `web/` 中的业务工作台，不需要启动 Python API、Redis 或媒体处理服务。

## 本地开发

需要 Node.js 20.19+（20.x）或 22.12+，以及 npm。从仓库根目录运行：

```bash
npm ci --prefix site
```

```bash
npm --prefix site run dev
```

打开 http://127.0.0.1:5173/。端口被占用时会直接报错，避免误开另一个服务。

Claude Desktop 中可使用本地 `.claude/launch.json` 的 `product-hero` 配置启动预览；该文件被仓库忽略。配置命令与上面相同，端口为 5173。

## 构建与预览

```bash
npm --prefix site run build
```

```bash
npm --prefix site run preview
```

预览地址是 http://127.0.0.1:4173/。`site/dist/` 可作为独立静态站点发布，构建资源采用相对路径。Vite preview 仅用于本地验收。当前业务 FastAPI 不托管该目录。

## 知识库

从首页导航或页脚进入[第一条双语字幕](http://127.0.0.1:5173/#wiki)，也可以从首屏和暂停公告直达[本地安装与启动](http://127.0.0.1:5173/#wiki/install)。阅读、搜索与复制命令都在前端完成。只有主动打开教程中的本机链接时才会访问工作台。静态部署无需配置服务端路由重写。

第一课的 61.5 秒演示可按时间跳转，另有八步图解、英文练习片、机器初稿与校对成片。[样式课](http://127.0.0.1:5173/#wiki/style)提供同一校对稿的三次真实烧录结果。[HTTP API](http://127.0.0.1:5173/#wiki/api)、[MCP](http://127.0.0.1:5173/#wiki/mcp)、[插件](http://127.0.0.1:5173/#wiki/plugins)和 [Webhook](http://127.0.0.1:5173/#wiki/webhook)覆盖接入与二次开发。Google Drive、配音等可选流程在对应教程里列出依赖。

- [Grok Bot 快速接入](http://127.0.0.1:5173/#wiki/grok-bot)提供首次部署指令。用 `prompt` 标记的 Markdown 代码块会显示「复制整段」，指令应包含项目地址和试跑步骤，不需要用户替换占位符。
- 教程放在 `src/content/wiki/<slug>.md`，第一行是一级标题，导语下用二级标题划分步骤。将文件名加入 `src/lib/wiki.js` 的 `wikiGroups`，分组顺序同时决定上一篇和下一篇。图标可在 `src/components/Wiki.jsx` 的 `icons` 中选择。
- 用 `#wiki/<slug>` 引用教程，末尾可加从 1 开始的章节序号。例如 `#wiki/faq/2` 定位 YouTube 下载报错。调整章节顺序时同步检查指向该节的链接。配图使用 `./media/` 下的站内资源。
- [练习素材及来源](public/media/README.md)随站点打包。将新图的原始尺寸登记在 `src/content/lesson-media.js`，防止懒加载时标题移位。视频封面、演示章节和分步图解也在这里维护。更新字幕时同步检查播放、下载及示例代码中的文件名和时间。
- 按 `/` 聚焦搜索框，输入标题或正文中的关键词，多个词用空格分隔。按 Escape 可以关闭目录或清除搜索。手机端通过「目录」展开全部文章。
- 在仓库根目录运行 `node --test site/test/wiki.test.js` 验证目录、链接、搜索和工作台文案。上线前检查桌面和手机的直达链接、主题切换、复制命令、前进后退，以及当前部署的模型名称和操作路径。

## 云端试用开关

**官网目前暂停提供免费云服务。** 首页主按钮指向本地部署指南，首屏「查看说明」和页脚「免费云服务说明」都指向 `#cloud-start` 公告。公告解释 InterBox 即将下线及后续恢复意向。暂停期间无需运行云端控制服务来预览官网。

| 构建命令 | 结果 |
| --- | --- |
| `npm --prefix site run build`（默认） | 官网显示暂停公告，保留本地部署和联系入口 |
| `npm --prefix site run build:no-trial` | 自托管版隐藏试用和公告，移除 `#cloud-start` 及对应链接，首屏「开始使用」进入站内安装指南 |

两种构建目前均不包含试用 API 客户端，也不请求 `/api/trials`。`SUBTRANS_ENABLE_CLOUD_TRIAL=0` 始终选择自托管版。其他值使用官网设置，暂停期间即使传入 `1` 也只显示公告。

恢复试用时，先核实[云端控制服务](../docs/instabox-quick-start.md)可用，再将 `vite.config.js` 中的 `freeCloudPaused` 改为 `false`，更新暂停状态测试并重新构建官网。InstaBox API Key 与 `SUBTRANS_LAUNCHER_SECRET` 只保存在控制服务端。

## 内容和交互

- `src/App.jsx`：首屏文案、平台标识与处理流程信息条、导航、使用指南和 GitHub 链接、主题与视频播放状态。
- `src/styles.css`：首屏布局、主题变量、响应式样式和文字入场效果。
- `src/components/HeroPreview.jsx` / `.css`：首屏右侧双语字幕动画示意，使用现有 GSAP 循环展示四组原文和译文，波形起伏、时间轴播放头、片段填充与处理步骤同步变化。离屏、标签页隐藏和宣传视频播放时暂停；系统减少动态效果时显示静态首句。手机端堆叠到文案下方。
- `src/components/GhostFibers.jsx` / `.css`：用户指定的 React Bits 光纤组件。
- `src/components/VideoSection.jsx` / `.css`：第二屏标题、宣传片播放器、播放状态、滚动离屏暂停与加载失败重试。
- `src/components/Particles.jsx` / `.css`：第二、第三屏共用的粒子背景，按独立模块延迟加载。
- `src/components/BackgroundStage.jsx` / `.css`：固定背景与滚动叠化，仅在光纤、混合、粒子模式边界切换 React 状态；逐帧透明度由 GSAP 控制。
- `src/components/SplitText.jsx`：用户指定的 React Bits 逐字标题，使用 GSAP / `@gsap/react`。
- `src/components/AdvantagesSection.jsx` / `.css`：第四版文字为主的核心优势区，分别说明可插拔插件、本地与云端模型、多平台来源、处理流程扩展。
- `src/components/TrueFocus.jsx` / `.css`：参考 React Bits True Focus 的关键词聚焦框，适配现有 GSAP、悬停、视口变化及系统减少动态效果设置。
- `src/components/GetStartedSection.jsx` / `.css`：云端快速使用、自行部署与联系沟通入口。
- `src/components/CloudQuickStart.jsx` / `.css`：共享的云端试用创建、真实启动阶段、就绪入口、到期与结束试用交互。
- `src/hooks/use-cloud-trial.js`、`src/lib/cloud-trial-{api,controller}.js`：同源 API、状态恢复、重复点击去重、GET-only 异常恢复与轮询清理。私有 VM 启动脚本位于 `../src/instabox_launcher/bootstrap.sh`，不再打包进网页。
- `src/components/SiteFooter.jsx` / `.css`：品牌、多列导航、GitHub 和返回顶部。
- `src/content/site-links.js`：卡片与页脚使用的真实仓库及文档链接，集中维护。
- `public/media/`：知识库练习视频、工作台截图与[素材来源说明](public/media/README.md)。
- `public/brand.svg`：复用仓库 `docs/assets/eye-subtitles-logo.svg`。

主题跟随系统设置，可手动切换。首屏标题上方标注“TranslatedSubs视频字幕工作台”，底部信息条展示 YouTube、TikTok、X / Twitter、本地视频标识，以及导入、转写、翻译、校对、导出的处理流程。背景支持鼠标聚焦和点击光脉冲；视频播放时自动暂停并关闭背景交互。系统开启“减少动态效果”时保持静态画面。手机屏幕减少粒子数量和渲染分辨率。无 WebGL2 时仍显示文案、按钮与静态底色。

**仅在开启试用开关的构建中**，首屏“快速使用”与 `#cloud-start` 共用试用状态：点击后通过维护方部署的服务端启动器，在维护方 InstaBox 账号内创建独立机器；页面只查询进度并在就绪后提供自动登录的工作台链接。访客无需 InstaBox 账号或复制脚本。刷新恢复已有试用，重复点击不会重复创建；缺配置时明确显示在线体验未开放。InstaBox API Key 仅保存在启动器，不进入前端环境变量或试用机。服务端配置、同源转发及基础服务与模型的边界见 [InstaBox 一键试用部署文档](../docs/instabox-quick-start.md)。“宣传视频”与“核心优势”导航分别跳到 `#film`、`#advantages`，也可以自然向下滚动到达。视频与优势区不强制满屏，按内容自然撑高以减少段间空白。视频不自动播放，点击后开启原生控制，播放时暂停共享背景；视频离屏或标签页隐藏时暂停播放，结束后可重播。页面不再提供单独的手动动效暂停按钮。

控制服务也可通过 `SUBTRANS_LAUNCHER_MODE=fixed` 和 `SUBTRANS_LAUNCHER_MACHINE_ID` 复用预先配置的云端工作台。此模式的 GET 只读机器、端口和健康状态；用户点击“启动云端工作台”后才会调用机器启动接口，并在健康检查通过后显示与机器 ID 匹配的无令牌链接。所有访客使用同一工作台及现有数据，固定模式不创建或删除机器。配置见 [部署文档](../docs/instabox-quick-start.md#1-准备维护方配置)。

[宣传视频](http://127.0.0.1:5173/#film)使用仓库内的 [MP4](../docs/assets/translatedsubs-promo.mp4) 和[封面](../docs/assets/translatedsubs-promo.webp)。开发和构建时请保留仓库的 `docs/assets/` 目录。Vite 会将两份素材打包到 `site/dist/assets/`，部署时只需发布 `site/dist/`。更换宣传片时，请同步核对播放器的时长、分辨率和无障碍说明。含对白的版本还应提供字幕。

开始使用区提供 GitHub 自行部署与现有公开联系渠道；页脚只列出真实存在的文档和社区入口。没有虚构销售承诺、联系方式、社交账号或条款页面。[常见问题](src/content/wiki/faq.md)在知识库中维护。

## 验证

常规文案和版式迭代采用最小验证：运行一次 `npm --prefix site run build`，检查桌面/手机无横向溢出，再确认本次新增或修改的交互及控制台错误。云端试用状态与客户端测试使用 `npm --prefix site test`；控制服务和工作台鉴权的相关测试见 [InstaBox 文档](../docs/instabox-quick-start.md#验证与上线验收)。只扩大到本次受影响的行为，不默认运行全量测试。`build:no-trial` 构建应检查首屏主按钮为「开始使用」、无 `#cloud-start` 与页脚「云端试用」，且网络面板零条 `/api/trials` 请求；只有开启试用的构建在未配置同源控制服务时才显示试用暂不可用。

## 第三方组件

GhostFibers 来自 [React Bits](https://github.com/DavidHDev/react-bits)，固定版本 [14330e6](https://github.com/DavidHDev/react-bits/commit/14330e6963f6c5ddd773ee2af844d0630c22b958)，与本次用户提供的 JavaScript + CSS 实现对应。上游源码保留，参数在 `BackgroundStage.jsx` 中调整。

Particles 固定版本 [482ab1c](https://github.com/DavidHDev/react-bits/commit/482ab1cd3f567467a8dc9f49683bcefe54223e2c)，采用用户指定的 JavaScript + CSS WebGL2 实现，无额外运行依赖。集成时保留所有 GL 资源和监听器清理，但移除了 cleanup 中的主动 `loseContext()`，以兼容 React StrictMode 重复初始化同一 canvas。

SplitText 与 GhostFibers 固定到同一上游提交 `14330e6`，组件使用官方 GSAP SplitText 与 ScrollTrigger；中文逐字进入后保持显示，不循环隐藏，系统减少动态效果时直接显示完整文本。

True Focus 的视觉参考固定提交 `14330e6` 的 [上游组件](https://github.com/DavidHDev/react-bits/blob/14330e6963f6c5ddd773ee2af844d0630c22b958/src/content/TextAnimations/TrueFocus/TrueFocus.jsx)。本站用现有 GSAP 实现相同四角框与关键词模糊效果，避免引入 Motion；仅可见时自动轮换，暂停时停止，减少动态效果时文字全部清晰且不轮换。

React Bits 组件及视觉适配遵循 MIT + Commons Clause，原文保存在 [public/licenses/react-bits.md](public/licenses/react-bits.md)，构建时随站点分发。GSAP 与 `@gsap/react` 遵循 [GreenSock standard no-charge license](https://gsap.com/standard-license)，不视为 MIT。仓库其他代码的许可证不因此改变。Manrope 字体通过 npm 自托管，浏览器无需连接外部字体 CDN。
