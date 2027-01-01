# 上游同步指南 / Upstream Sync

Comfy-Cli-Plus 是 [Comfy-Org/comfy-cli](https://github.com/Comfy-Org/comfy-cli) 的独立衍生仓库（非 GitHub Fork）。上游 git 历史已并入 `main`：`git merge-base main upstream/main` 就是上次同步到的上游提交，之后每次同步都按普通的 git merge 处理即可。

> 仓库的 Contributors 会包含上游作者，这是预期行为，不再做贡献者清理。

## 日常同步

```powershell
git fetch upstream --tags
git switch main
git merge --no-edit upstream/main
git push origin main
```

- 没有冲突时，git 会自动生成一个 merge 提交，一次完成。
- 想给 merge 提交加签署：`git merge --no-edit --signoff upstream/main`。
- 查看这次会带进来哪些上游提交：`git log --oneline HEAD..upstream/main`。

如果更喜欢线性历史（可选）：`git fetch upstream --tags && git switch main && git rebase upstream/main && git push --force-with-lease origin main`。rebase 会改写提交 SHA，单人维护的仓库可用；出现冲突时的处理方式与 merge 相同。

## 发生冲突时

冲突通常只出现在本仓库也改过、上游也改过的文件（例如 `README.md`）。手动解决后：

```powershell
git add -A
git commit --signoff        # merge 冲突时沿用 merge 提交信息
git push origin main
```

放弃本次合并：`git merge --abort`。

## 本仓库相对上游的有意差异

上游后续改到下面这些文件时可能产生冲突，按本地决策保留，不要被上游改动带回去：

- **已删除的上游 CI 配置**（组织专用、依赖本仓库不存在的 secrets / 自托管 runner，或指向本仓库没有的 Codecov 项目）：
  - `.github/codecov.yml`
  - `.github/workflows/cla.yml`
  - `.github/workflows/ci-cursor-review.yml`
  - `.github/workflows/detect-unreviewed-merge.yml`
  - `.github/workflows/groom.yml`
  - `.github/workflows/public-repo-hygiene.yml`
  - `.github/workflows/publish_package.yml`
  - `.github/workflows/refresh-cql-catalogs.yml`
  - `.github/workflows/run-on-gpu.yml`

  测试 `tests/scripts/test_cla_allowlist.py` 只针对已删除的 `cla.yml`，已一并删除；若上游修改了其中某个文件或测试，merge 会报 modify/delete 冲突（或把文件重新加回来）：保持删除即可，`git rm <file>` 后继续提交。
- **`.github/workflows/pytest.yml` 有本地改写**：权限收窄为 `contents: read`，去掉 Codecov 上传步骤；上游改到同一文件时手工合并，保持这两点。
- **`CONTRIBUTING.md` 有本地改写**：去掉 CLA 签名要求与 Codecov 上传说明，`Cutting a release` 改为本仓库不发布 PyPI、无自动发布流程的说明。
- **`.github/dependabot.yml` 有本地改写**：删掉提及已删除 workflow 的注释与 `Comfy-Org/github-workflows` 的 ignore 规则（`agents-md-integrity.yml` 已随账号治理接入删除，仓内不再引用该 reusable）。
- **账号治理接入（2027-01-01，ADR-0036 / ADR-0037）**：`AGENTS.md`、`CLAUDE.md` 仅本地保留、不入库（`.gitignore` 忽略）；新增 `.editorconfig`、`.github/CODEOWNERS`、`SECURITY.md`、`CODE_OF_CONDUCT.md`、`docs/agent-contract.md`（由 `ReSerendipity/.github` 模板生成或逐字节同步）；删除 `.github/workflows/agents-md-integrity.yml`（上游检查要求跟踪 `AGENTS.md`，与账号治理 §7.1 冲突）；`.github/workflows/{build-and-test,litegraph-parity,pytest,ruff_check,test-mac,test-windows}.yml` 的 `actions/checkout` / `actions/setup-python` 钉 40 位 SHA（§19.4）。
- **本仓库新增**：`docs/upstream-sync.md`、`docs/troubleshooting.md`、`comfy_cli/command/doctor.py`、`comfy_cli/schemas/doctor.json`、`tests/comfy_cli/command/test_doctor.py` 及对应的 `README.md` 章节与 changelog fragment。
- **`README.md` 有本地改写**（非官方声明、Prerequisites、Quick Start 等）：上游改到同一区域时按语义手工合并。

## 自检

```powershell
git log -1 --format="%h %an <%ae> %s"
git merge-base main upstream/main
git status -sb
```

## 合规提示

- 保留 `LICENSE`、源文件版权头与上游署名，GPL-3.0 义务照常。
- 对外描述保持 "Unofficial / 非官方，未获 Comfy Org 背书"。
