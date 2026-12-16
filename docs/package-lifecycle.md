# Harness 打包、发布与一键初始化

Harness 的发行物是带 `harness-package.json` 清单的 `tar.gz`。清单记录
版本、源 Git revision、支持的平台/安装范围和每个 payload 文件的 SHA-256。
安装时会先校验清单与文件哈希，再写入目标目录。

## 快速使用

在 Harness 仓库的 `services/multiagents/` 目录执行：

```bash
# 1. 打包
python package.py build --version 2.0.0 --output dist

# 2. 发布到本地目录仓库
python package.py publish \
  --package dist/harness-multiagents-2.0.0.tar.gz \
  --repository /srv/harness-packages

# 3. 从本地仓库下载最新版
python package.py download \
  --source /srv/harness-packages \
  --output /tmp/harness-download

# 4. 一键安装到项目
python package.py install \
  --source /srv/harness-packages \
  --target /path/to/project \
  --scope project \
  --platform claude,codex

# 5. 一键创建工作区并安装
python package.py init \
  --target /path/to/project \
  --platform all \
  --business-domain general \
  --enabled-reviewers security,logic,performance

# 6. 终端问答初始化（适合首次接入）
python scripts/interactive-init.py
```

远程 Git 仓库：

```bash
python package.py publish \
  --package dist/harness-multiagents-2.0.0.tar.gz \
  --repository https://git.example.com/team/harness-packages.git

python package.py install \
  --source https://git.example.com/team/harness-packages.git \
  --target /path/to/project \
  --platform codex

python package.py init \
  --package https://git.example.com/team/harness-packages.git \
  --version 2.0.0 \
  --target /path/to/project \
  --platform codex
```

远程发布会 clone → 更新 `packages/index.json` → commit → push；不会强推，
也不会改写仓库中的无关文件。远程操作需要当前用户已经配置 Git 凭据。

## 安装范围

- `--scope project --target <dir>`：安装到项目目录。
- `--scope user`：默认安装到当前用户目录；适合全局技能与 hooks。
- `--platform claude,codex,opencode,dsh`：只启用指定平台，默认 `all`。
- 默认适配器集合：`pipeline/bindings.yaml` 中 skill 类型绑定引用的适配器，加上
  bootstrap 技能（`sw-setup`、`sw-knowledge-agent`、`using-harness`）。
- `--all-skills`：安装包内全部技能目录。
- `--minimal`：仅安装四个核心入口技能。
- `--adapters sw-a,sw-b`：显式指定适配器集合（可重复，逗号分隔）。

安装器总是安装内核 `harness-closed-loop`、`harness-document-contracts` 以及运行态
`harness-closed-loop-runtime` 三个 wheel；技能适配器按上面的选择单独复制。
Agent 模板只为选中的技能安装，OpenCode 的 `skills/` 也使用同一选择。
`<target>/.harness/installation.json` 记录平台和已安装的 `adapters`，方便 Agent
核对。同参数重复安装是字节级幂等的：包名、版本、scope、平台集合和适配器集合
都未变时文件不会被重写，`installed_at` 不会漂移。OpenCode 安装会复制插件和
选中的 skills，并保留已有配置文件；DSH 安装把技能复制到 `.agents/skills/`
（与 Codex 共用，不另建 `.dsh/skills/`），不安装 hooks 和 `agents/*.md`，行为规则由
`AGENTS.md` 承载。重装时会清理框架旧版的 `pipeline/pipeline.py`、
`pipeline/adapters/export_dsh_templates.py` 和 `pipeline/dsh-templates/sw-*.json`，
不会再安装旧闭包脚本。

## Agent 对话初始化

在已安装 Harness 技能的 Agent 中直接说：

> 帮我把 Harness 安装到 `/path/to/project`，使用本地仓库最新版，启用 Codex，
> 业务域为 internal-tools，审核只保留 logic。

`sw-controller` 将请求路由到 `sw-setup`。`sw-setup` 会确认目标、来源、版本、
平台、业务域和写入计划，然后执行 `package.py init`。初始化会创建：

```text
services/
knowledge/
_context/config.yaml
_context/config.user.yaml
.worktree/
```

不会覆盖已有配置。`services/` 仍需要用户放入一个或多个独立 Git 源码仓；
目录为空时初始化完成，但开发流程会在服务发现前阻塞并给出下一步提示。

如果当前 Agent 尚未安装，可以执行 `python scripts/interactive-init.py`，通过终端
问答完成相同的参数收集和初始化。脚本最终仍调用 `package.py init`，因此两条路径
使用同一套幂等、保留已有配置的实现。

## 框架源码与独立安装

源码仓库中框架位于 `framework/`，包含独立的内核、运行态、契约和项目控制面模板：

```text
framework/
├── kernel/closed_loop
├── runtime/closed_loop_runtime
├── contracts/document_contracts
├── pipeline/
├── install.py
└── tests/
```

只安装框架（不安装 skills）时：

```bash
python framework/install.py --target /path/to/project
```

根安装器 `install.py` 在安装 skills 时会复用这个框架安装器；框架的三个包各有
`pyproject.toml`，也可以分别构建和发布。

## 仓库结构

发布目录只维护 `packages/`：

```text
packages/
├── index.json
├── harness-multiagents-2.0.0.tar.gz
└── harness-multiagents-2.0.0.tar.gz.sha256
```

`index.json` 的 `latest` 指向最新版本，也可以通过 `--version` 安装历史版本。
本地目录和远程 Git 仓库使用相同索引格式，因此可以先离线验证，再迁移到远程。
