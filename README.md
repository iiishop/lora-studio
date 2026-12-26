# LoRA Studio

从源图分组、选框裁切、视觉标注到 LoRA 训练与固定题目对比的本地工作台。React 和 PyWebView 共用回环 HTTP 服务。请使用可信的本机项目和训练环境。

## 目录导航

- 根目录的 `studio.py` 和 `web_studio.py` 分别启动 Tk 和 Web 工作台。直接运行无需安装项目包。
- [lora_studio/core](lora_studio/core) 包含 Tk 界面、标注和训练逻辑。训练命令调用 `lora_studio/core/train_entry.py`。手动工具可用 `python lora_studio/core/auto_retrain.py --help` 和 `python lora_studio/core/flow_terms.py --help`。
- [lora_studio/web](lora_studio/web) 包含注册表、HTTP 服务和桌面宿主。[frontend](frontend) 保存 React 源码。构建产物仍在 `frontend/dist`，项目仍在仓库根目录的 `projects/`。
- [tests](tests) 集中存放 Python 测试。[scripts/checks](scripts/checks)、[scripts/comfy](scripts/comfy) 和 [scripts/tools](scripts/tools) 分别存放排查脚本、ComfyUI 实验和辅助工具。运行旧脚本前请核对本机路径和模型依赖。
- [工作台使用说明](docs/工作台使用说明.md) · [多套装训练](docs/多套装训练.md) · [套装素材模板](docs/套装素材模板.zip) · [选图清单](docs/雅努斯选图清单-167.md)
- [设计](docs/DESIGN.md) · [产品](docs/PRODUCT.md) · [工作区](docs/workspace.md)

## Windows 11 启动

- 原 Tkinter 工作台继续使用 `启动训练工作台.bat` 或原训练环境中的 `.venv\Scripts\python.exe studio.py`。原有训练依赖、模型及 sd-scripts 仍需单独安装。
- 新入口需要 uv、Node.js 24 和 WebView2。双击 `启动新工作台.bat` 首次构建并启动。更新前端后用 `启动新工作台.bat --rebuild` 重建。新入口使用独立的 `.venv-web`，避免 uv 清理原训练环境。

## 手动运行与 Linux 验证

在仓库根目录的 Bash 或 Git Bash 中运行。Windows 下也可在 PowerShell 中先设置 `$env:UV_PROJECT_ENVIRONMENT=".venv-web"`。

```bash
export UV_PROJECT_ENVIRONMENT=.venv-web
uv sync --locked --python 3.12 --extra desktop
cd frontend
npm ci
npm run build
cd ..
uv run --locked --extra desktop web_studio.py
```

无桌面环境时，构建后运行 `uv run --locked web_studio.py --browser --allow-dry-run`，打开终端打印的本机地址。开发时可用 `--dev --port 8000` 配合 Vite 代理。按 Ctrl+C 关闭浏览器服务，单独关标签页不会停止训练。

## 六站快捷操作与批量审阅

- 点击顶栏键盘图标，或在工作区按 `?` 查看当前站快捷键并开关单字符命令。按 `G` 后在 1.2 秒内按 `1` 至 `6` 切站。素材图格、裁切工作区和审阅队列用 `J` / `K` 切换下一项或上一项。输入法组字时不触发这些命令。
- 在裁切画布用 `N` 新建、`Delete` 删除、`0` 适应、`1` 原像素、`+` / `-` 缩放。按住空格拖动平移。用 `Ctrl+Z` / `Ctrl+Shift+Z` 撤销和重做画布编辑或批改预览。文本框沿用系统撤销。macOS 浏览器用 ⌘ 代替 Ctrl。
- 审阅正文用 `Ctrl+S` 保存当前修改，`Ctrl+Enter` 在保存成功后进入下一项，未改动时直接前进。正文上方显示刚保存的组、框号和档位，光标移到下一框。末项完成后焦点回到状态筛选。项目模式和纯标签设置有改动时随当前项保存。
- 在「批量操作」选择查找替换或加前后缀。勾选优先，没有勾选时作用于当前筛选的全部匹配框。只改当前档正文，按字面区分大小写，空替换删除命中内容。请自行加入分隔符，核对旧文、新文和训练全文，再逐框取消或整批应用。跳过未保存、空档、冲突和失效项。当前审阅会话可用「撤回上次」预览反向修改，需再次确认，仅限原裁切和正文仍匹配的框。
- 「按组重打」只处理一个组内的目标框与当前档。默认仅补缺，覆盖已有正文需主动勾选。审阅时切换选区或组后，请在新范围重新勾选。先核对模型、主机、请求范围与费用，再确认发送。外发请求无法撤回。写入结果不明时先重读核对，避免重复添加前缀。
- 停训后刷新，在训练配置核对停止步与最近可恢复步，载入断点后重新预检再续训。仅有权重不能恢复优化器。同一窗口和项目切站返回时保留对比题目、左右运行与步数、联动和视野。刷新会清除临时视野与未提交的参数草稿。

## 训练与恢复

完成导入、裁切与标注审阅，排除不用的样本，检查触发词、档位和输出目录。预检后确认显存等风险再启动。真实 MOSS 训练沿用 `lora_studio/core/studio_core.py` 的 PY、SD、TE、TOK、VAE 与 BASE_ROOTS。请在启动前配置好 `.venv/Scripts/python.exe`、`sd-scripts/moss_image_train_network.py`、底模、文本编码器、分词器和 VAE。预检检查路径和显存，无法保证驱动及依赖版本兼容。显存紧张时先释放 ComfyUI 资源。

仅测试时显式添加 `--allow-dry-run` 并在界面选择演练。演练真实导出选框和标注，模拟步数、Loss 和断点。带 DRY RUN 标识的样张是合成示意，不反映生成质量。演练没有模型权重。

默认产物位于项目的 `runs/train/<运行 ID>` 或 `runs/dry_run/<运行 ID>`。历史索引在本机 `projects/.training.sqlite`。保留索引和产物目录。停止后等待进程退出，只从已核对的状态续训。保持项目、源图、模式与参数一致，可调整输出目录和目标总步数。续训单独生成新版本。仅有权重时无法恢复优化器。

## 硬件建议与数据集体检

- `GET /api/hardware/profile?project_id=…` 返回第 0 张 NVIDIA 卡的总量、空闲量、进程占用、驱动、主存、磁盘、Python 和缺失文件。容量单位为 MiB。plans 按模型 ID 返回推荐尺寸、rank、预算和最终参数的显存估算，使用与 assess 相同的估算公式。没有读数时 GPU 为 null。模拟只用于测试，真实启动重新检查本机。
- `POST /api/hardware/assess` 传 `{model_id,params,project_id?}`，返回估算值 required_mib、level、reasons 和可选用的降压参数 patch。它只评估资源，训练入口另看 capabilities 和预检。训练建议取近期至多三次空闲量的最低值，预留总量的 12% 或 1 GiB 中较大者。ComfyUI 占用已计入空闲量。没有同机峰值验证，勿把估算当作实训保证。
- `GET /api/projects/{pid}/diagnostics` 返回 version、summary、issues、groups、tags。按纳入的源图和有效框检查重复、分辨率、比例、分组、标注、词冲突和触发词覆盖。按 issues[].targets 定位。比对后排除用项目 PATCH 传 version、comparison（含源文件版本及适用的裁切版本）和 items，仅设 excluded=true。409 时重新读取再比对。排除可撤销，原图保留。

## 模型、导出与本地扩展

`GET /api/registry/models` 中 status 表示适配器是否存在。分别查看 capabilities.export、dry_run、train。演练还需要 dry_run_available 为真。MOSS 保留本机实训、样张与续训。其他内置模型及其扩展可导出、可在开启演练时模拟训练，实训由外部环境完成。演练不会运行外部脚本或验证权重。

|模型 ID|训练器与权重组件（文件名省略 .safetensors）|标注与注意事项|
|---|---|---|
|sdxl、pony|sd-scripts · pretrained_model_name_or_path|1024 多桶。Pony 用全局词、变体词和质量标签，先核实 XL 架构、预测类型、双编码器和许可|
|flux|sd-scripts · pretrained_model_name_or_path、clip_l、t5xxl、ae|FLUX.1 dev，自然语言长句|
|anima|sd-scripts · pretrained_model_name_or_path、qwen3、vae|Qwen3 0.6B 和 Qwen-Image VAE|
|qwen|musubi-tuner · dit、text_encoder、vae|Qwen-Image original，Qwen2.5-VL，使用原始 bf16 权重|
|krea2|musubi-tuner · dit、text_encoder、vae|Krea 2 RAW、Qwen3-VL 4B、Qwen-Image VAE，长句描述|

1. 另行安装 [sd-scripts](https://github.com/kohya-ss/sd-scripts/tree/88ff6b5391e89822d0463df8769591273d0d28b1) 或 [musubi-tuner](https://github.com/kohya-ss/musubi-tuner/tree/f8a1b03794a49239a3539015075f5123d6c07d66)。默认查找仓库根下同名目录及其独立 .venv，可用 LORA_SD_SCRIPTS、LORA_MUSUBI 指向对应目录。组件放在 `models/<模型 ID>/<组件>.safetensors`，可用 LORA_WEIGHTS 替换 models 根目录。MOSS 继续用原路径。先在独立环境检查 Python 依赖、Accelerate、CUDA、bf16、优化器和可选 FP8 支持，再核对脚本版本、磁盘、权重与许可。工作台仅静态检查路径。
2. `GET /api/projects/{pid}/training` 返回 params、recommended 和 recommendation。新模型以每框人物 15、画风 30、服装或物件 40 次曝光作为实验起点，画风学习率减半。单卡微批和累积默认均为 1，epochs 只作折算，导出只设置总步数。显存不足时按分辨率档位和 rank 降档复核，仍超预算则标记 avoid。手改项默认不参与推荐覆盖，勾选应用后可撤销。MOSS 保留原步数取整和参数。
3. 向同一路径下的 `/preview` 或 `/export` POST `{version,params}`。前者预览，后者成功时 exported=true，写入输出根目录的 `export/<唯一 ID>`。检查 checks 和 output_dir。每次导出独立，未完成的目录不可用于训练。MOSS 使用 dataset.toml 与 command.json，缺底模时先替换 models/moss/base.safetensors 占位路径。其他模型写入裁切 PNG、同名 TXT、images.json、dataset.toml、run.toml 和 commands.json。配置使用绝对路径，移动后需更新。核对后在对应引擎根目录、激活其环境，按 commands.json 的参数数组顺序逐条运行，前一步成功后再继续。musubi 依次缓存潜变量、缓存文本、训练。修改图文后重新导出。生成的命令不经过 shell，保留带空格的路径。

将如下内容保存为仓库根目录的 `local-profiles/ink.json`，重启工作台。也可设置 LORA_PROFILES 指向专用目录，使用同字段的平铺 TOML。每个文件一个模型，UTF-8，最多 64 KiB。

```json
{"id":"ink-xl","name":"Ink XL","template":"sdxl","vram_mib":9216,"rank":12,"lr":0.0001,"res":1024}
```

必填 id、name、template。template 只能引用表中内置 ID，其余参数省略时继承模板。完整校验见 `GET /api/registry/profile-schema`。禁止自定义脚本、路径、网络模块和额外参数。按文件名顺序加载，重复 ID、非法文件跳过并记入注册表 errors。自定义权重目录使用新 ID。全新引擎仍需可信代码接入。

## 开发扩展

在 `lora_studio/web/workbench.py` 的 ModelRegistry 注册唯一 ID 的 ModelProfile。未绑定适配器的模板只可预览。接入训练时参考 MossAdapter 和 `lora_studio/web/web_moss.py`，提供默认值、按任务与样本数计算的推荐值、字段定义、依赖检查及导出命令。独立训练格式还需实现对应的进度、断点与产物校验。任务类型在 TaskTypeRegistry 中声明。客户端从 `/api/registry/models` 读取字段和能力。训练器、Python 路径和执行逻辑仅由可信本地代码提供。

离线回归可在安装 Tk 和 Xvfb 的 Linux 上运行 `xvfb-run -a uv run --locked python -m pytest --offline-training`。在 `frontend/` 下运行 `npm ci && npm run typecheck && npm test && npm run build` 验证前端。仅用合成测试数据。请勿提交项目、图片、密钥、权重或运行产物。
