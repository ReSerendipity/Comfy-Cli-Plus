# Troubleshooting

Start with `comfy doctor`: it checks Python, Git, GPU, disk, network, the ComfyUI workspace, checkpoints and the local server in one read-only pass, and prints a fix hint for every warning or failure (see the [README](../README.md#checking-your-setup-with-comfy-doctor)). If `comfy` itself will not start, skip to [The `comfy` command is not found](#the-comfy-command-is-not-found).

When a problem persists, include the output of `comfy doctor` (plus `comfy --json doctor` if CI or a script is involved) and the exact command you ran when [opening an issue](https://github.com/ReSerendipity/Comfy-Cli-Plus/issues).

## The `comfy` command is not found

- **The virtual environment is not active.** Activate it (`.\.venv\Scripts\Activate.ps1`, `source .venv/bin/activate`) and retry; `comfy doctor` reports which interpreter it is running under.
- **Installed with pipx / uv tool.** Run `pipx list` or `uv tool list` to see whether `comfy` is there; if PATH changed, reopen the terminal.
- **Wrong `comfy` on PATH.** Upstream `comfy-cli` from PyPI also installs a `comfy` command. Check which file wins (`where comfy` on Windows, `which -a comfy` elsewhere); reinstall from this repository inside the environment you want to use: `pip install -e .` (from a clone) or `pip install git+https://github.com/ReSerendipity/Comfy-Cli-Plus.git`.

## Python and virtual environment problems

- **`python` is 3.9 or older** — `comfy` refuses to install. `comfy doctor` reports `fail` for Python. Install Python 3.10–3.13 (3.12 or 3.13 recommended) and recreate the virtual environment.
- **Python newer than 3.13** — works unless a dependency lacks wheels; `comfy doctor` warns. Use Python 3.13 for the ComfyUI environment if `comfy install` fails building wheels.
- **`comfy install` put packages into the system Python** — `comfy install` installs into the *active* interpreter. Deactivate, create a venv, reactivate, then reinstall the CLI and rerun `comfy install`. `comfy doctor` warns when you are on a system interpreter.

## `comfy install` fails

| Symptom | Cause | Fix |
| --- | --- | --- |
| `git` not found / clone fails | Git missing from `PATH` | Install Git, reopen the terminal, verify with `comfy doctor` (Git row) |
| Timeout cloning ComfyUI / ComfyUI-Manager | GitHub unreachable | Check `comfy doctor` network row; configure `HTTPS_PROXY` / `HTTP_PROXY`. Git has its own proxy setting: `git config --global http.proxy http://127.0.0.1:<port>` |
| PyTorch / CUDA wheel download fails or is very slow | `download.pytorch.org` slow or blocked | Retry — the install is resumable with `comfy install --restore`. Pick a specific wheel line with `--cuda-version <13.0\|12.9\|12.8>` (NVIDIA), `--rocm-version` with `--amd`, `--m-series`, or `--cpu` |
| Dependency resolution is slow | pip resolver | Use `comfy install --fast-deps` (installs with `uv`) |
| Install aborted half-way | Partial workspace | Re-run `comfy install --restore` |
| Disk fills up | PyTorch/CUDA wheels + ComfyUI | Free at least 8–10 GB on the target drive; choose another location with `comfy --workspace=D:\comfy install --fast-deps` |

### Behind a proxy or in mainland China (mirrors)

`comfy doctor`'s network row tells you which hosts are unreachable. The CLI's Python package installs honor the usual environment variables:

```powershell
# pip / uv package index (pick a mirror you trust)
$env:PIP_INDEX_URL = "https://pypi.tuna.tsinghua.edu.cn/simple"
# Hugging Face model downloads (huggingface_hub honors HF_ENDPOINT)
$env:HF_ENDPOINT = "https://hf-mirror.com"
# HTTPS proxy for all Python HTTP clients
$env:HTTPS_PROXY = "http://127.0.0.1:7890"
$env:HTTP_PROXY  = "http://127.0.0.1:7890"
```

- GitHub and `download.pytorch.org` have no reliable public mirror; a proxy/VPN is usually needed when `comfy doctor` marks them `fail`.
- `--cuda-version` only selects a wheel line; it does not install a GPU driver. NVIDIA driver updates come from NVIDIA, AMD from AMD.

## Launch problems

- **Port 8188 already in use** — stop the other ComfyUI instance, or pick another port: `comfy launch --background -- --port 8189`, then tell the CLI where the server is via `COMFY_LOCAL_URL=http://127.0.0.1:8189` (or `--host` / `--port` on `comfy run`).
- **`comfy env` says the server is not running** — start it with `comfy launch --background`; check the "Background ComfyUI" section of `comfy env`; stop a stuck instance with `comfy stop`.
- **Launch fails immediately** — run `comfy launch` in the foreground to see ComfyUI's own error; make sure the dependencies were installed into the same environment the CLI launches with (`comfy doctor` shows both).
- **Using an all-in-one bundle (e.g. Aki / 秋叶整合包)** — bundles carry their own embedded Python and pre-installed dependencies. `comfy launch` starts ComfyUI with *your CLI's* Python environment, not the bundle's `python\python.exe`, so it can fail on missing packages. Start the bundle with its own launcher (绘世启动器 / `run_nvidia_gpu.bat`) and let the CLI talk to it over HTTP instead: keep `COMFY_LOCAL_URL` pointing at the running server (default `http://127.0.0.1:8188`) and use `comfy run --workflow …` / `comfy model download …`. `comfy doctor` will show the server row as `ok` once the bundle is up.

## `comfy run` problems

- **"no checkpoint" / the image looks wrong** — `--prompt` uses the bundled SD1.5 text2img graph, which prefers `v1-5-pruned-emaonly-fp16.safetensors`. If that file is not in the workspace's `models/checkpoints`, the CLI substitutes an installed checkpoint and says which one; pin another with `--set checkpoint=<file name>`. Install one with `comfy model download --url <url> --type checkpoints`. `comfy doctor` warns when the folder has no model files.
- **UI-format workflow JSON** — export with **File → Export (API)**; `comfy run` auto-converts UI-format JSON, but nodes not installed in your workspace cannot run.
- **Command returns a `prompt_id` instead of an image** — `comfy run` submits asynchronously unless `--wait` is passed. Follow up with `comfy jobs wait <prompt_id>`, then `comfy download <prompt_id> -o ./outputs`. Outputs also stay in `<workspace>/ComfyUI/output`.
- **`--wait` times out** — the default per-event timeout is finite; pass `--timeout <seconds>` for large models or slow machines.
- **Runs go to the cloud by accident** — check `comfy which` / `comfy env` for the selected route; `--where local` forces local execution. Set the default back with `comfy set-default --where local`.

## Out of memory (OOM)

- The CLI is not the process doing inference: OOM happens in the ComfyUI server. Free cached memory first: `comfy free` (add `--free-memory` to reset the executor as well).
- Restart the server with ComfyUI's low-VRAM flags: `comfy launch --background -- --lowvram` (or `--normalvram`, `--novram`).
- Use a smaller checkpoint (SD1.5-class instead of SDXL/Flux), or route the workflow to the cloud (`--where cloud`).

## Update problems

- **Targets** — `comfy update` updates ComfyUI itself (target `comfy`, the default); `comfy update cli` updates the CLI, and `comfy update all` runs ComfyUI, the CLI and custom nodes. Custom nodes alone: `comfy node update`.
- **`comfy update all` stops or still exits 0 after a failure** — without `--exit-on-fail`, a failing custom-node update is printed but `all` still exits 0. Pass `--exit-on-fail` in scripts when the first failure should stop the run with a non-zero exit code.
- **Switching to (or back to) a release** — `comfy update comfy --version latest` (newest stable tag), `--version 0.3.0`, or `--version nightly` to roll forward again. A version number checks out a tag (detached HEAD). Uncommitted workspace changes are stashed first and never popped automatically; pass `--no-stash` to refuse the switch instead. Dependencies are reinstalled from `requirements.txt`; torch is left untouched.

## ComfyUI-Manager and custom nodes

- Node installation failures usually come from Git or network problems — check the network row of `comfy doctor` and retry `comfy node install <name>`.
- To get back to a known-good set: `comfy node restore-snapshot <file>` (see `comfy node --help`).

## Still stuck

Collect and attach:

1. `comfy doctor` output (and `comfy --json doctor` output if you pipe commands).
2. `comfy --version`, your OS, and whether you use a GPU driver / CPU / cloud.
3. The exact command you ran and the full error text.

Open an issue at <https://github.com/ReSerendipity/Comfy-Cli-Plus/issues>. If the same problem happens with upstream comfy-cli, report it at <https://github.com/Comfy-Org/comfy-cli/issues>.

## 中文速查

先运行 `comfy doctor` 看哪一项是 `fail` / `warn`，按表格下方的提示逐项修复后重跑：

```powershell
comfy doctor                  # 表格 + 修复提示
comfy doctor --skip-network   # 离线跳过网络探测
comfy --json doctor           # 给脚本/CI 用的 envelope JSON
```

- **Python**：需 3.10–3.13，并先激活虚拟环境（`python -m venv .venv`），否则包装进系统 Python。
- **Git 缺失 / 克隆超时**：装 Git；给 Git 单独设代理 `git config --global http.proxy http://127.0.0.1:<端口>`，Python 侧设 `$env:HTTPS_PROXY`。
- **国内网络**：pip 源可设 `$env:PIP_INDEX_URL`（如清华源），模型下载可设 `$env:HF_ENDPOINT = "https://hf-mirror.com"`；GitHub 与 `download.pytorch.org` 一般需要代理。
- **安装中断**：`comfy install --restore` 续装；慢时加 `--fast-deps`；显卡对应 `--cuda-version` / `--amd` / `--m-series` / `--cpu`。
- **秋叶整合包**：不要用 `comfy launch` 去起整合包（它用的是当前 CLI 的 Python）。用绘世启动器启动，再让 CLI 通过 `COMFY_LOCAL_URL=http://127.0.0.1:8188` 走 HTTP 执行 `comfy run --workflow ...`。
- **出图失败 / 没有模型**：`comfy model download --url <地址> --type checkpoints`；`comfy run` 不加 `--wait` 会立刻返回 `prompt_id`，再用 `comfy jobs wait <id>` 和 `comfy download <id> -o ./outputs`。
- **爆显存**：`comfy free`，重启时 `comfy launch --background -- --lowvram`，换小模型，或 `--where cloud`。
- 提 issue 请附 `comfy doctor` 输出、系统/显卡信息、完整命令与报错。
