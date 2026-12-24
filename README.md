# OFFBALL

**See What the Ball Can't Tell You.**

OFFBALL 是一个面向足球比赛追踪数据的分析项目。它希望把球员每场比赛的数据转化为可观察、可比较、可追溯的表现信息，并逐步发展为结合历史比赛记忆与 AI 分析的足球数据平台。

> 当前重点是单场比赛 CSV 数据分析与可视化。RAG、AI 深度分析、硬件实时采集等功能仍在规划或开发中；请以仓库中实际代码为准。

## 项目演示

以下为 OFFBALL 当前可视化界面的截图。截图使用模拟数据，主要展示球员跑动指标、跑动轨迹、活动热力图、动态回放和上下半场对比界面。

![OFFBALL dashboard preview](docs/images/offball-dashboard.png)

## 当前功能

- 读取足球比赛追踪 CSV 数据
- 按球员和上下半场整理运动数据
- 生成球员移动轨迹可视化
- 生成球员活动热力图
- 展示比赛过程中的动态移动效果
- 汇总跑动距离、位置等可用指标
- 支持命令行分析和本地网页服务模式

## 环境要求

- Python 3.9+
- 建议使用虚拟环境
- 输入文件为符合项目字段要求的 CSV

## 快速开始

克隆仓库：

```bash
git clone https://github.com/keallry/agent-data-analyst.git
cd agent-data-analyst
```

创建并激活虚拟环境：

```bash
python3 -m venv .venv
source .venv/bin/activate
```

安装依赖（如果仓库提供 requirements.txt）：

```bash
pip install -r requirements.txt
```

Windows PowerShell 激活虚拟环境：

```powershell
.venv\\Scripts\\Activate.ps1
```

## 使用方法

### 1. 分析一场比赛

将 CSV 文件放入 `data/` 目录，然后运行：

```bash
python offball.py data/比赛.csv
```

### 2. 启动本地可视化服务

```bash
python offball.py --serve
```

启动后，以终端打印的本地地址为准，在浏览器中打开页面。

### 3. 在 Python 代码中调用

项目主程序提供了可导入的分析函数，例如：

```python
from offball import analyze_csv, summary, build_documents
```

具体参数和返回结构请以当前版本的 `offball.py` 为准。

## 数据格式

程序需要的核心字段包括：

| 字段 | 含义 |
|---|---|
| `player_id` | 球员标识 |
| `half` | 半场标识 |
| `elapsed_seconds` | 当前半场经过时间 |
| `interval_seconds` | 当前时间段长度 |
| `interval_distance_m` | 当前时间段移动距离（米） |
| `position_x_m` | X 轴位置（米） |
| `position_y_m` | Y 轴位置（米） |

请使用脱敏或模拟数据进行公开演示。未经授权，不要上传可识别真实球员身份的个人数据或比赛数据。

## 技术方向

- Python：数据处理与分析
- Pandas：结构化数据处理
- Matplotlib：数据可视化
- FastAPI / WebSocket：后续服务化与实时数据推送
- ChromaDB / RAG：后续历史比赛知识检索
- DeepSeek：后续 AI 分析
- ESP32-S3 / GPS / MPU6050：后续穿戴式数据采集

## 开发路线

| 阶段 | 目标 | 状态 |
|---|---|---|
| 1 | 单场足球追踪 CSV 分析 | 已实现基础版本 |
| 2 | 轨迹、热力图与动态可视化 | 已实现基础版本 |
| 3 | 多场比赛数据管理与历史对比 | 规划中 |
| 4 | RAG 历史比赛知识库 | 规划中 |
| 5 | DeepSeek AI 足球表现分析 | 规划中 |
| 6 | FastAPI 服务化与网页完善 | 持续开发 |
| 7 | ESP32 传感器与 GPS 数据采集 | 硬件调试中 |
| 8 | 实时数据监控 | 规划中 |

## 开发原则

1. **数据真实**：分析结论必须来自实际数据；资料不足时明确说明。
2. **结果可追溯**：尽可能保留指标定义、时间范围和统计口径。
3. **保护隐私**：不要提交 API Key、个人信息或未经授权的球员数据。
4. **逐步迭代**：已实现功能与规划功能明确区分。

## 参与与反馈

欢迎提交 Issue 反馈问题、建议或功能想法。项目仍在持续开发，欢迎交流与贡献。

## License

本项目的开源许可请以仓库根目录中的 `LICENSE` 文件为准。
