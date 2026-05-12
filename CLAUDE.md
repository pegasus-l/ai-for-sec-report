# AI for Sec 前沿技术速报生成器

## Purpose

自动化监控 arxiv 论文和 GitHub 项目，按 AI Agent 技术全景图的 8 个维度分类，生成面向白盒代码安全审计团队的前沿技术速报。

## 覆盖范围

### 8维分类体系

1. **推理与规划** — 任务分解、CoT、ToT、Reflexion、错误归因
2. **记忆与上下文管理** — 上下文压缩、长期记忆、知识图谱、RAG
3. **工具调用** — MCP、Function Call、工具编排、工具创建
4. **技能管理** — 技能库、技能检索、技能优化（GRPO/RL）
5. **自进化** — Harness进化、Prompt优化、经验蒸馏、能力内化
6. **多Agent协作** — 调度、知识共享、对抗共识
7. **验证与评估** — 自验证、对抗验证、形式化验证、可观测性
8. **AI for Sec** — 渗透测试、Fuzzing、代码审计、Exploit生成、二进制分析

### 数据源

- **arxiv**: 6个分类（cs.CR/AI/SE/LG/CL/MA）+ 30条关键词查询
- **GitHub**: 34个topics + 18条关键词 + 9条创建查询

## 评分标准

核心问题：**这个工作能否帮助我们用AI主动发现代码中的未知漏洞？**

| 分数 | 级别 | 标准 |
|------|------|------|
| 8-10 | 直接可用 | 可直接应用于漏洞发现，或直接提升Agent系统能力 |
| 6-7 | 有明确迁移路径 | 能明确迁移到白盒审计自进化系统 |
| 4-5 | 间接相关 | 理论相关但迁移路径不清晰 |
| 0-3 | 不相关 | 与代码安全审计无关 |

### 校准规则

- 无AI/LLM组件 → max 3分
- 纯API wrapper → max 5分
- stars < 50 → 成熟度扣分
- 需要模型微调 → 降1-2分（我们用闭源模型）
- 主动发现漏洞 > 被动防御
- 有可复现代码 > 纯论文

### 不关注的方向（0-3分）

- 恶意软件检测/分类（被动防御）
- 入侵检测/威胁监控（防御系统）
- 需要修改模型架构的方法
- 纯密码学/区块链/隐私
- 网络安全策略/合规/风险管理
- AI安全/对齐/越狱防御
- 传统安全工具（无AI组件）

## Project Structure

- `config/keywords.json` — 搜索关键词配置
- `config/categories.json` — 8维分类定义
- `scripts/fetch_arxiv.py` — arxiv 3-pass 抓取
- `scripts/fetch_github.py` — GitHub 双通道抓取
- `scripts/enrich.py` — 元数据补充（star、upvotes、组织）
- `skills/generate-report.md` — 报告生成 skill
- `output/raw/` — 原始抓取数据
- `output/reports/` — 生成的速报
- `state.json` — 扫描状态

## Key Commands

- 生成速报: `/generate-report`
- 手动抓取: `python scripts/fetch_arxiv.py` / `python scripts/fetch_github.py`
- 补充元数据: `python scripts/enrich.py output/raw/candidates.json`

## Technical Notes

- arxiv: 三轮扫描（RSS + API回填 + 关键词搜索30天回溯）
- GitHub: 双通道（新建项目 + 活跃更新项目）
- 设置 GITHUB_TOKEN 环境变量提升 API 限额（30 req/min vs 10）
- Paper-repo 双向关联：从论文摘要提取 GitHub 链接，从 repo description 提取 arxiv ID
- upvotes 数据来源：HuggingFace Papers API
- 报告语言：中文
