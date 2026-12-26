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

## 训练与恢复

完成导入、裁切与标注审阅，排除不用的样本，检查触发词、档位和输出目录。预检后确认显存等风险再启动。真实 MOSS 训练沿用 `lora_studio/core/studio_core.py` 的 PY、SD、TE、TOK、VAE 与 BASE_ROOTS。请在启动前配置好 `.venv/Scripts/python.exe`、`sd-scripts/moss_image_train_network.py`、底模、文本编码器、分词器和 VAE。预检检查路径和显存，无法保证驱动及依赖版本兼容。显存紧张时先释放 ComfyUI 资源。

仅测试时显式添加 `--allow-dry-run` 并在界面选择演练。演练真实导出选框和标注，模拟步数、Loss 和断点。带 DRY RUN 标识的样张是合成示意，不反映生成质量。演练没有模型权重。

默认产物位于项目的 `runs/train/<运行 ID>` 或 `runs/dry_run/<运行 ID>`。历史索引在本机 `projects/.training.sqlite`。保留索引和产物目录。停止后等待进程退出，只从已核对的状态续训。保持项目、源图、模式与参数一致，可调整输出目录和目标总步数。续训单独生成新版本。仅有权重时无法恢复优化器。

## 扩展

在 `lora_studio/web/workbench.py` 的 ModelRegistry 注册唯一 ID 的 ModelProfile。未绑定适配器的模板只可预览。接入训练时参考 MossAdapter 和 `lora_studio/web/web_moss.py`，提供默认值、按任务与样本数计算的推荐值、字段定义、依赖检查及导出命令。独立训练格式还需实现对应的进度、断点与产物校验。任务类型在 TaskTypeRegistry 中声明。客户端从 `/api/registry/models` 读取字段和能力。训练器、Python 路径和执行逻辑仅由可信本地代码提供。

离线回归可在安装 Tk 和 Xvfb 的 Linux 上运行 `xvfb-run -a uv run --locked python -m pytest --offline-training`。在 `frontend/` 下运行 `npm ci && npm run typecheck && npm test && npm run build` 验证前端。仅用合成测试数据。请勿提交项目、图片、密钥、权重或运行产物。
