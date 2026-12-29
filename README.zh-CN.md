# actions-speedup

[English](README.md)

这是给 Claude Code、Codex 等编程助手用的技能。它能找出每次改完代码为什么要等这么久，帮你加快构建和测试，也能检查测试到底能发现哪些错误。单机、本地多机和各类 CI 都能用。

> 我每次改完代码都要等很久才知道对不对。帮我查一下整个流程，看看哪些地方最值得改，别漏掉有用的检查。

## 它会查什么

- **时间花在哪儿。** 从保存代码一路查到排队、构建、测试和打包，分别算出多久能看到第一条有用的报错、多久能完成验收。
- **哪些工作重复了。** 追查重复构建、代码生成、环境准备和失败重跑。核实谁在用产物，检查缓存会不会返回旧结果。
- **测试有没有用。** 用已知错误检查漏测，用不影响行为的改动检查误报。两条测试同时失败，也可能各自保护了不同的行为。

可以从[本地命令和日志](references/local.md)或[测试价值审查](references/value.md)开始。使用 [GitHub Actions](references/github-actions.md) 时，还会查工作流历史和 [16 项检查清单](references/checklist.md)。

报告提速前会核对测试名单、必检任务和构建产物。100 倍目标可以用来倒推时间预算，实际提速以测量结果为准。

## 安装

```bash
npx skills add yuwen-cool/actions-speedup
```

也可以把整个文件夹复制到 agent 的 Skill 目录（Claude Code 是 `~/.claude/skills/`，Codex 是 `~/.codex/skills/`）。

使用 Python 3.9+ 标准库。只有在线读取 GitHub Actions 的脚本需要已登录的 `gh`。

## 脚本

| 脚本 | 作用 |
|---|---|
| `speedup.py` | 分析历史、测量命令、核对名单和产物，用 `probe` 对比已知错误和无害改动的测试报告 |
| `ci_diagnose.py` | 用于 GitHub Actions，测量运行历史，读取最慢两条工作流里最慢几个 job 的日志，扫描 workflow 文件，输出编号的线索清单。大约 60–100 次 API 调用，一分钟左右 |
| `ci_profile.py` | 只测量；加 `--branch` 可以比较改动分支和基准分支 |
| `test_times.py` | 从普通日志、JUnit XML 或 Actions 日志取逐个测试的耗时，标出每次耗时都几乎一样的测试 |
| `workflow_scan.py` | 静态扫描 workflow 文件里的常见浪费 |
| `test_scripts.py`, `test_speedup.py` | 上面几个脚本的离线测试 |

默认只读：在你同意之前不执行仓库代码、不改文件；GitHub 上的每次写操作都会先问你。

## 原 GitHub Actions 流程的评测

数据来自对公开仓库的盲测。这些仓库后来都合并过 CI 提速 PR。测试时让 agent 拿到 PR 之前的代码和 CI 历史，看不到 PR 本身，再把它的发现和维护者的实际改动对照打分。详见 [evals/results.md](evals/results.md)。

6 个仓库、21 个答案点，4 种方法的结果：

| | 得分 | 每次诊断的 API 调用 |
|---|---|---|
| @HiTw93 的 10 条 CI 提示词 | 14.5 | agent 自己调用 |
| **原 GitHub Actions 版** | 12 | 约 60–100 |
| GitHub awesome-copilot `github-actions-efficiency` | 10.5 | agent 自己调用 |
| StarSling `ci-speedup` | 8.5 | 580–1744 |

又在 8 个新仓库上测过：每种方法跑两次，由两个人分别打分（作者本人，以及看不到方法名的 Codex）。本 Skill 和提示词差距只有几分，提示词略高：满分 62 分，本 Skill 25.25 分，提示词 28.25 分。在一个私有项目上，用本 Skill 改完后，真实 CI 从 35 分钟、30 分钟降到 9 分钟、6 分钟，测试仍是同样的 4,121 个。

**和其他方法的区别：**

- **强在代码内部的原因：** 测试和构建脚本里的问题它最擅长，比如 CMake 配置阶段的二次方查找、每个测试都真实等待 30 秒、拖慢整个套件的那两个泄漏测试。
- **卫生项偏弱：** 有时会觉得某个改动省的时间太少，就不改了，比如 `go build -a`、同一个服务编译了两遍；更简单的提示词反而会直接改掉。
- **更保守：** 去掉矩阵分支、PR 上跳过测试这类会降低保障的改动，它交给你决定，不会自己动手。

**局限：** 每种方法每个仓库只跑了一到两次，后几轮才有两个打分人，真实 CI 只跑过一个仓库，所以这些分数只能当参考，不能当排名。

## 致谢

本 Skill 借鉴了下面这些人和项目的思路，在此致谢。没有照搬任何文字或代码：我们把所有文件和这些来源逐一比对过，除了标准的 workflow 写法（比如 `cancel-in-progress` 的表达式），没有 8 个词以上的连续重合。

- **@HiTw93**：10 条 CI 提速提示词，改编成了检查单的第 1–10 项。包括把每个 job 拆成排队、准备、执行三段，只取消 PR 上的旧运行，本地连续构建两次。
- **Owen Gretzinger**，《How I made our CI 20x faster》：用 hook 而不是写在 AGENTS.md 里的一行来做推送前检查，以及换用更快的工具。
- **@PaulSangleF**：编辑时自动格式化；多个 agent 共用一台机器时，限制同时跑的重型检查数量。
- **GitHub awesome-copilot `github-actions-efficiency`**（MIT）：安全改动的护栏，以及预期收益和实测收益分开报告。
- **GitHub awesome-copilot `github-actions-hardening`**（MIT）：改完 workflow 之后的安全自查。
- **StarSling `ci-speedup`**（MIT）：只报告能测出来的东西，以及“最长链”的分析视角。
- **@JexLau**：在前后对比报告里列出哪些东西*没有*变。

## 许可证

MIT，见 [LICENSE](LICENSE)。
