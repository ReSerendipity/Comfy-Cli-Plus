# 上游同步 SOP / Upstream Sync

Comfy-Cli-Plus 的 git 历史是一条独立的孤儿历史（单个初始导入提交 `b48d809b`），上游 [Comfy-Org/comfy-cli](https://github.com/Comfy-Org/comfy-cli) 的提交**不会**出现在本仓库的默认分支历史里。

目标：同步官方更新时，**继续不让上游 commit 作者进入本仓库的贡献者（Contributors）统计**。

## 核心原则

GitHub 的贡献者统计只算「默认分支（`main`）上合入的提交作者 + 提交里的 co-author」（非默认分支、合并提交、空提交不计）。所以：

- 把上游更新当作一次**快照**：`git merge --squash --allow-unrelated-histories upstream/main` → 生成一条**由本仓库作者署名**的普通提交
- 提交信息不写上游作者，也不出现指向上游作者的 `Co-authored-by:` trailer
- 基线 commit 记录在根目录 `UPSTREAM.md`，它是旧基线的唯一事实来源

### 禁止的做法

| 做法 | 后果 |
| --- | --- |
| `git merge upstream/main` / `git rebase upstream/main` | 上游提交及原作者直接进入 `main`，贡献者列表又变回 50+ 人 |
| `git cherry-pick <上游提交>` | 保留原作者 |
| commit message 写 `Co-authored-by: <上游作者>` | co-author 同样计入贡献者 |
| 把任何 `upstream/*` 分支推到 `origin` | 多分支混淆，没必要 |
| 在 GitHub 上点 Fork / Sync fork | 本仓库不是 fork，也不要这么做 |

## 一键脚本（推荐）

`scripts/sync_upstream.py`（只用 Python 标准库，Python 3.10+）：

```powershell
# 1) 先看：fetch 上游并列出新增提交，不改任何东西
python scripts/sync_upstream.py --dry-run

# 2) 同步：squash 合并 + 更新 UPSTREAM.md（Baseline commit/tag/date）+ 以本仓库身份 commit（带 -s 签署）
python scripts/sync_upstream.py

# 3) 推送（或在第 2 步直接加 --push 一步到位）
git push origin main
```

脚本做的事：

1. 校验：工作区干净、当前分支是 `main`、`origin` 与 `upstream` 远程都在
2. `git fetch upstream --tags`
3. 读 `UPSTREAM.md` 的 `Baseline commit` 当旧基线，与 `upstream/main` 比较；相同就直接退出
4. 列出 `<旧基线>..upstream/main` 的新增提交（最多显示 20 条）
5. `git merge --squash --allow-unrelated-histories upstream/main`
6. 把 `UPSTREAM.md` 的 Baseline commit / tag / date 更新为新提交
7. `git add -A` → `git commit -s -m "sync: upstream comfy-cli <旧8位> -> <新8位>"`（作者是本地 git 用户，无 Co-authored-by）
8. 打印历史里出现过的 commit 作者列表做确认；带 `--push` 时再 `git push origin main`

### 冲突了怎么办

自有改动（改名、优化）和上游改到同一个文件时，squash 合并会停下并返回非零。按脚本提示手动收尾：

```powershell
# 解决冲突文件后
git add -A
# 手工把 UPSTREAM.md 的 Baseline commit / tag / date 改成脚本输出的新基线
git commit -s -m "sync: upstream comfy-cli <旧8位> -> <新8位>"
# 想放弃（还没 commit 时）
git reset --hard HEAD
```

## 手动流程（脚本不可用时）

```powershell
git fetch upstream --tags
git rev-parse upstream/main                                   # 新基线
git log --oneline --no-merges <旧基线>..upstream/main          # 看新增
git merge --squash --allow-unrelated-histories upstream/main  # 冲突则处理后 git add -A
# 编辑 UPSTREAM.md：Baseline commit / Baseline tag / Baseline date
git add -A
git commit -s -m "sync: upstream comfy-cli <旧8位> -> <新8位>"
git push origin main
```

> 注意：不要用 `git rev-list HEAD..upstream/main` 来数「落后多少」——我们和上游的历史不相连，那样会把上游全部 1200+ 个提交都算成新增；增量要用 `UPSTREAM.md` 里的基线算。

## 同步后自检

```powershell
git log --format="%an" | Sort-Object -Unique          # 应只有 ReSerendipity 一个作者
git log -1 --format="%an <%ae>"                       # 同步提交的作者
gh api repos/ReSerendipity/Comfy-Cli-Plus/contributors --jq ".[].login"   # 应只有 ReSerendipity
```

> GitHub 的贡献者统计有缓存：重写历史或新提交后，侧栏 / API 最长要约 24 小时才刷新，别被旧数字吓到。

## 合规提示

- 同步只改变 git 历史与作者统计，不改变 GPL-3.0 义务：`LICENSE`、源文件版权头、`UPSTREAM.md` 里的上游信息照常保留
- 对外描述保持 "Unofficial / 非官方，未获 Comfy Org 背书"
