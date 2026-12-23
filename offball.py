"""OFFBALL | 单场足球追踪数据分析（Python 3.9+，离线模式只用标准库）。

运行   python offball.py data/比赛.csv
服务   python offball.py --serve
导入   from offball import analyze_csv, summary, build_documents, render_html

每行代表一个时间段。elapsed_seconds 是该段开始时的半场秒数，
interval_seconds 是该段时长。每行坐标是该段结束位置，单位米，原点在球场左下角。
"""
import argparse
import csv
import io
import json
import math
from pathlib import Path

REQUIRED = {
    "player_id", "half", "elapsed_seconds", "interval_seconds",
    "interval_distance_m", "position_x_m", "position_y_m",
}
HALVES = {1: "上半场", 2: "下半场"}
EPS = 1e-7
MAX_ROWS = 200_000


def number(value, name, line):
    """拒绝空值、无穷大和 NaN，避免生成浏览器无法解析的 JSON。"""
    try:
        result = float(value)
        if math.isfinite(result):
            return result
    except (ValueError, TypeError):
        pass
    raise ValueError(f"第 {line} 行的 {name} 需要填有限数字。")


def read_rows(stream, length, width):
    """先按球员、半场分组，后面只在组内按时间排序。"""
    reader = csv.DictReader(stream, strict=True)
    header = [s.strip().lstrip("\ufeff") for s in (reader.fieldnames or [])]
    if len(header) != len(set(header)):
        raise ValueError("表头中有重复的列名。")
    missing = REQUIRED - set(header)
    if missing:
        raise ValueError("CSV 缺少这些列 — " + ", ".join(sorted(missing)))
    reader.fieldnames = header
    players = {}
    match = None
    count = 0
    for row in reader:
        line = reader.line_num
        count += 1
        if count > MAX_ROWS:
            raise ValueError(f"单场最多支持 {MAX_ROWS:,} 行，请先拆分文件。")
        if None in row or None in row.values():
            raise ValueError(f"第 {line} 行列数与表头不同，请检查分隔符。")
        row = {key: value.strip() for key, value in row.items()}
        match_id = row.get("match_id", "local")
        if not match_id or (match is not None and match != match_id):
            raise ValueError("比赛编号为空或存在多场比赛，请每次导入一场。")
        match = match_id
        pid = row["player_id"]
        if not pid:
            raise ValueError(f"第 {line} 行缺少 player_id。")
        team = row.get("team", "")
        shirt = row.get("jersey_number", "")
        player = players.setdefault(pid, {"team": team, "jersey_number": shirt, "groups": {}})
        if (team, shirt) != (player["team"], player["jersey_number"]):
            raise ValueError(f"第 {line} 行 {pid} 的球队或球衣号码不一致。请使用全场唯一的 ID。")

        def read(field):
            return number(row[field], field, line)

        half = read("half")
        if half not in HALVES:
            raise ValueError(f"第 {line} 行 half 应为 1 或 2。")
        t, dt = read("elapsed_seconds"), read("interval_seconds")
        distance = read("interval_distance_m")
        x, y = read("position_x_m"), read("position_y_m")
        if not (dt >= 1e-6 and 0 <= t < t + dt <= 86400 and 0 <= distance <= 1e6):
            raise ValueError(f"第 {line} 行时间、时长或距离超出范围。请检查单位和正负号。")
        if not (0 <= x <= length and 0 <= y <= width):
            raise ValueError(f"第 {line} 行坐标越界，请确认场地为 {length:g} × {width:g} 米。")
        speed = None
        if row.get("speed_kmh", "").lower() not in ("", "na", "nan", "n/a", "null", "none"):
            speed = read("speed_kmh")
            if not 0 <= speed <= 1e5:
                raise ValueError(f"第 {line} 行速度超出范围。")
        flag = read("sprint_flag") if row.get("sprint_flag", "") else None
        if flag not in (None, 0, 1):
            raise ValueError(f"第 {line} 行 sprint_flag 只能是 0、1 或空值。")
        # 短字段仅在内部轨迹数组使用。d 是本段米数，v 是原始段均速。
        player["groups"].setdefault(int(half), []).append(
            dict(t=t, dt=dt, d=distance, x=x, y=y, v=speed, sprint=flag)
        )
    if not count:
        raise ValueError("CSV 没有数据行。")
    return match, players, count


def analyze_half(rows, pid, half):
    """相邻记录之间留有时间空档时，轨迹线和冲刺段都断开。"""
    rows.sort(key=lambda row: row["t"])
    total = 0.0
    previous_end = None
    gaps = bouts = 0
    in_sprint = False
    for point in rows:
        start = point["t"]
        if previous_end is not None and start < previous_end - EPS:
            raise ValueError(f"{pid} {HALVES[half]}第 {start:g} 秒存在重复或重叠记录。")
        gap = previous_end is not None and start > previous_end + EPS
        gaps += int(gap)
        if point["sprint"] == 1 and (gap or not in_sprint):
            bouts += 1
        in_sprint = point["sprint"] == 1
        previous_end = start + point["dt"]
        point["before"] = round(total, 8)  # 回放到本段开始时已经跑过的米数
        total += point["d"]

    duration = math.fsum(p["dt"] for p in rows)
    distance = math.fsum(p["d"] for p in rows)
    observed = [p for p in rows if p["v"] is not None]
    peak = max(observed, key=lambda p: p["v"], default=None)
    center = [round(math.fsum(p[axis] * p["dt"] for p in rows) / duration, 2)
              for axis in ("x", "y")]
    return {
        "half": half, "samples": len(rows), "start_s": rows[0]["t"], "end_s": previous_end,
        "duration_s": round(duration, 8), "distance_m": round(distance, 6),
        "avg_kmh": round(distance / duration * 3.6, 4),
        "peak_kmh": peak["v"] if peak else None,
        "peak_start_s": peak["t"] if peak else None,
        "missing_speed": len(rows) - len(observed), "gaps": gaps,
        "sprint_bouts": bouts if all(p["sprint"] is not None for p in rows) else None,
        "center_m": center,
    }


def analyze_csv(source, length=40.0, width=20.0):
    """接收 CSV 文件路径、文件字节或文本流。返回可直接 JSON 序列化的字典。"""
    if not (1 <= length <= 1000 and 1 <= width <= 1000):
        raise ValueError("场地长宽均须在 1 至 1000 米范围内。")
    if isinstance(source, (str, Path)):
        with open(source, encoding="utf-8-sig", newline="") as stream:
            return analyze_csv(stream, length, width)
    if isinstance(source, bytes):
        source = io.StringIO(source.decode("utf-8-sig"), newline="")
    match, players, count = read_rows(source, length, width)
    result = {
        "match_id": match, "length_m": length, "width_m": width, "rows": count,
        "players": [], "tracks": [],
    }
    for pid, player in sorted(players.items()):
        groups = player["groups"]
        halves = [analyze_half(groups[h], pid, h) for h in sorted(groups)]
        distance = sum(h["distance_m"] for h in halves)
        duration = sum(h["duration_s"] for h in halves)
        change = None
        if len(halves) == 2 and halves[0]["distance_m"] > 0:
            change = round(100 * (halves[1]["distance_m"] / halves[0]["distance_m"] - 1), 2)
        result["players"].append({
            "player_id": pid, "team": player["team"], "jersey_number": player["jersey_number"],
            "distance_m": round(distance, 6), "duration_s": duration,
            "avg_kmh": round(distance / duration * 3.6, 4),
            "distance_change_pct": change, "halves": halves,
        })
        # 数组下标对应 players 的下标，避免把不同球员或半场的轨迹相连。
        result["tracks"].append({str(h): groups[h] for h in groups})
    return result


def summary(result):
    """供 API 和模型调用，去掉逐点轨迹。"""
    return {key: value for key, value in result.items() if key != "tracks"}


def build_documents(result):
    """给将来的 RAG 准备每人每半场一条事实。这里只构造文档，不调用模型。"""
    docs = []
    for player in result["players"]:
        pid = player["player_id"]
        for h in player["halves"]:
            meta = {"match_id": result["match_id"], "player_id": pid, "half": h["half"],
                    "team": player["team"], "jersey_number": player["jersey_number"]}
            name = player["team"] + (player["jersey_number"] + " 号" if player["jersey_number"] else "")
            peak = "无有效速度记录" if h["peak_kmh"] is None else f"最高记录段均速 {h['peak_kmh']:.2f} km/h"
            text = (f"比赛 {result['match_id']}，{name}（{pid}）{HALVES[h['half']]}。"
                    f"有效记录 {h['duration_s']:g} 秒，跑动 {h['distance_m']:.2f} 米，"
                    f"均速 {h['avg_kmh']:.2f} km/h，{peak}。"
                    f"速度缺失 {h['missing_speed']} 条，记录中断 {h['gaps']} 处。")
            key = json.dumps([result["match_id"], pid, h["half"]], ensure_ascii=False)
            docs.append({"id": key, "document": text, "metadata": meta})
    return docs


def render_html(result):
    # 用户数据只作为 JSON 注入，标签和脚本结束符需要转义。
    payload = json.dumps(result, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    return TEMPLATE.replace("__OFFBALL_DATA__", payload.replace("<", "\\u003c"))


def export(result, folder):
    """输出离线报告、汇总和知识库素材。原 CSV 保持不变。"""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "report.html").write_text(render_html(result), encoding="utf-8")
    stats = json.dumps(summary(result), ensure_ascii=False, allow_nan=False, indent=2)
    (folder / "analysis.json").write_text(stats + "\n", encoding="utf-8")
    with (folder / "documents.jsonl").open("w", encoding="utf-8") as out:
        for doc in build_documents(result):
            out.write(json.dumps(doc, ensure_ascii=False, allow_nan=False) + "\n")


# -------- 可选的本地上传服务。使用离线命令时不会导入 FastAPI。 --------
UPLOAD_PAGE = """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>OFFBALL · 导入 CSV</title>
<style>
body{background:#0d1317;color:#f4f8f8;font:16px/1.65 system-ui,sans-serif;margin:0}
main{width:min(92%,560px);margin:10vh auto}strong{font:bold italic 24px Arial;color:#cdff63}
form{margin:22px 0;background:#161e23;border:1px solid #2b383e;padding:24px;border-radius:18px}
input,button{font:inherit;box-sizing:border-box;padding:10px;background:#0d1317;
border:1px solid #34444a;border-radius:9px;color:#fff;width:100%;margin:7px 0}
button{background:#cdff63;color:#14200c;cursor:pointer;font-weight:700;margin-top:18px}
div{display:flex;gap:18px}label{min-width:0;flex:1}small,p{color:#a4b4bb}code{overflow-wrap:anywhere}
</style><main><strong>OFFBALL</strong><h1>导入球员跑动数据</h1>
<p>选择一场比赛的 UTF-8 CSV。数据在本地处理，单次上传上限 16 MiB。</p>
<form action="/report" method="post" enctype="multipart/form-data">
<label>比赛文件<input type="file" name="file" accept=".csv" required></label>
<div><label>球场长度 (m)<input type="number" step="any" min="1" max="1000" value="40" name="length" required></label>
<label>球场宽度 (m)<input type="number" step="any" min="1" max="1000" value="20" name="width" required></label></div>
<button>生成分析报告 →</button></form><small>必需列<br><code>__COLUMNS__</code></small></main></html>"""


def create_app():
    """可单独运行，也可在已有项目中复用 analyze_csv(await file.read())。"""
    from fastapi import FastAPI, File, Form, HTTPException, UploadFile
    from fastapi.responses import HTMLResponse, PlainTextResponse

    app = FastAPI(title="OFFBALL", version="1.0")
    max_bytes = 16 * 1024 * 1024

    def parse(file, length, width):
        content = file.file.read(max_bytes + 1)
        if len(content) > max_bytes:
            raise HTTPException(413, "CSV 超过上传限制 16 MiB。")
        try:
            return analyze_csv(content, length, width)
        except UnicodeDecodeError:
            raise HTTPException(400, "请将文件另存为 UTF-8 编码的 CSV。")
        except (ValueError, csv.Error) as exc:
            raise HTTPException(400, str(exc))

    @app.get("/", response_class=HTMLResponse)
    def homepage():
        return UPLOAD_PAGE.replace("__COLUMNS__", ", ".join(sorted(REQUIRED)))

    @app.post("/report", response_class=HTMLResponse)
    def report(file: UploadFile = File(...), length: float = Form(40), width: float = Form(20)):
        try:
            return HTMLResponse(render_html(parse(file, length, width)), headers={"Cache-Control": "no-store"})
        except HTTPException as exc:
            return PlainTextResponse(str(exc.detail) + "\\n请返回上一页重新选择文件。", exc.status_code)

    @app.post("/analyze")
    def analyze(file: UploadFile = File(...), length: float = Form(40), width: float = Form(20)):
        return summary(parse(file, length, width))

    return app


def main():
    parser = argparse.ArgumentParser(description="生成 OFFBALL 足球分析报告，或启动本地 CSV 上传页。")
    parser.add_argument("csv_file", nargs="?", type=Path, help="单场 CSV 文件路径")
    parser.add_argument("--length", type=float, default=40.0, help="离线分析的场地长度，单位米")
    parser.add_argument("--width", type=float, default=20.0, help="离线分析的场地宽度，单位米")
    parser.add_argument("--out", type=Path, default=Path("offball_output"), help="输出目录，同名报告会更新")
    parser.add_argument("--serve", action="store_true", help="启动本地上传网页")
    parser.add_argument("--port", type=int, default=8001, help="本地服务端口")
    args = parser.parse_args()
    if args.serve:
        if args.csv_file:
            parser.error("使用 --serve 后，请在网页中选择文件。")
        try:
            import uvicorn
            app = create_app()
        except (ImportError, RuntimeError) as exc:
            parser.error(f"{exc}\\n请执行 python -m pip install fastapi uvicorn python-multipart")
        uvicorn.run(app, host="127.0.0.1", port=args.port)
        return
    if not args.csv_file:
        parser.error("请输入 CSV 文件路径，或使用 --serve 开启上传页。")
    try:
        result = analyze_csv(args.csv_file, args.length, args.width)
        export(result, args.out)
    except UnicodeDecodeError:
        parser.error("请把 CSV 保存成 UTF-8 编码。")
    except (ValueError, csv.Error, OSError) as exc:
        parser.error(str(exc))
    print(f"已分析 {len(result['players'])} 名球员，共 {result['rows']:,} 条记录。")
    print("请用浏览器打开", (args.out / "report.html").resolve())
    print("同一目录下还有 analysis.json 和 documents.jsonl。")


# -------- 浏览器端代码。直接用浏览器打开生成的 HTML，无需联网。 --------
TEMPLATE = r'''<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>OFFBALL · 球员跑动分析</title>
<style>
:root{color-scheme:dark;--bg:#0d1317;--card:#161e23;--ink:#f4f8f8;--muted:#a4b4bb;
--line:#2b383e;--lime:#cdff63;--teal:#52dfca;--radius:16px}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:14px/1.55 system-ui,"Microsoft YaHei",sans-serif;font-variant-numeric:tabular-nums}
main,nav{width:min(1280px,93%);margin:auto}
header{border-bottom:1px solid var(--line)}
nav,.row,.between,.toolbar,.selector,.controls,.legend,.labels{display:flex;align-items:center;gap:14px}
nav,.between,.toolbar,.labels{justify-content:space-between}
nav{min-height:64px}
.logo{display:flex;gap:9px;align-items:center;font:italic 950 22px Arial,sans-serif;letter-spacing:-1px}
.logo svg{width:30px;fill:var(--lime)}
.mark{border-left:1px solid #46545a;padding-left:16px;font:12px ui-monospace,monospace;color:var(--muted);overflow-wrap:anywhere}
.dim,.legend,.note,.labels,small{font-size:13px;color:var(--muted)}
h1,h2,h3,p{margin:0}
h1{font-size:clamp(24px,2.5vw,31px);font-weight:750;letter-spacing:-.7px}
h2{font-size:17px;font-weight:650}
h3{font-size:14px}
.toolbar{margin:24px 0 20px;flex-wrap:wrap}
.toolbar p{margin-top:4px}
button,select,a.action{font:inherit;border:1px solid #39474c;color:var(--ink);border-radius:9px;
padding:9px 14px;background:#1b252b;cursor:pointer;white-space:nowrap;text-decoration:none;line-height:1.4}
button:hover,select:hover,a.action:hover{border-color:var(--lime)}
button:focus-visible,select:focus-visible,input:focus-visible,a:focus-visible{outline:2px solid var(--teal);outline-offset:3px}
button:disabled{opacity:.38;cursor:default}
button.main,.segment .on{background:var(--lime);border-color:var(--lime);color:#14200c;font-weight:700}
button.main:hover,.segment .on:hover{background:#ddff97}
.selector{gap:10px;flex-wrap:wrap}
#person{max-width:310px;min-height:42px;font-weight:600}
.segment{display:flex;gap:3px;padding:3px;border:1px solid var(--line);border-radius:11px;background:#10181c}
.segment button{border-color:transparent;background:transparent;padding:6px 15px;border-radius:7px}
.segment button:not(.on):enabled:hover{color:var(--lime)}
.action{font-size:13px!important}
.metric,.card{background:var(--card);border:1px solid var(--line);border-radius:var(--radius)}
.metric{display:grid;grid-template-columns:repeat(4,1fr);padding:19px 0}
.metric div{padding:0 clamp(14px,2vw,32px);border-right:1px solid var(--line)}
.metric div:last-child{border:0}
.metric small{display:block}
.metric span{font:650 clamp(26px,2.5vw,34px)/1.35 Arial,sans-serif;letter-spacing:-.8px}
.metric b{font-size:13px;margin-left:7px;color:var(--muted);font-weight:500}
.metric div:first-child span,.accent{color:var(--lime)}
.grid{display:grid;grid-template-columns:1fr 1fr;gap:18px;margin:18px 0}
.card{min-width:0;padding:18px 20px}
.card .between{min-height:30px;margin-bottom:12px}
.flat{display:inline-flex;align-items:center;gap:5px;padding:4px 9px;font-size:12px;background:transparent;color:#ccdadf}
.flat svg{width:14px;stroke:currentColor;fill:none;stroke-width:1.8}
.field{background:#0d2627;border-radius:10px;display:block;width:100%;aspect-ratio:2/1;overflow:hidden;box-shadow:0 0 0 1px #ffffff0c}
.legend{gap:9px;margin-top:13px;flex-wrap:wrap;font-size:12px}
.pin{display:inline-flex;align-items:center;gap:6px}
.pin:before{content:"";border:2px solid #fff;width:7px;height:7px;border-radius:50%}
.pin.end:before{border-color:#ff8c6b;background:#ff8c6b;border-radius:1px;transform:rotate(45deg)}
.ramp{width:23%;height:7px;border-radius:9px;background:linear-gradient(90deg,#379de1,#43e9d2,#d0ff62)}
.ramp.heat{width:33%;background:linear-gradient(90deg,#163737,#206ac0,#12c8c4,#cafa57,#ffac34,#ff4d33)}
.spacer{flex:1}
#replay{grid-template-columns:minmax(0,1.5fr) minmax(335px,1fr);scroll-margin:14px}
#replay .card:first-child{display:flex;flex-direction:column;justify-content:center}
#replay label{display:flex;align-items:center;gap:6px;cursor:pointer}
input[type=checkbox]{width:16px;height:16px;accent-color:var(--lime);margin:0}
.controls{gap:11px;flex-wrap:wrap;margin-top:14px}
.controls button,.controls select{padding:7px 12px;height:36px}
#play{min-width:83px}
#clock{font:600 14px ui-monospace,monospace;color:var(--lime)}
#timeline{width:100%;margin:14px 0 0;height:8px;accent-color:var(--lime);cursor:pointer;display:block}
.telemetry{display:flex;flex-wrap:wrap;justify-content:space-between;gap:10px;margin-top:12px}
.telemetry strong{color:var(--ink);font-size:14px;font-weight:600}
table{border-collapse:collapse;width:100%;text-align:right;white-space:nowrap}
th,td{padding:9px 10px;color:#ecf2f3;font-size:13px;border-bottom:1px solid var(--line)}
th{font-weight:500;color:var(--muted)}
th:first-child,td:first-child{text-align:left;padding-left:0}
td:last-child,th:last-child{padding-right:0}
tr:last-child td{border:0}
#compare td:first-child{color:var(--muted)}
#compare td.active{color:var(--lime);font-weight:650}
#insight{border-left:3px solid var(--lime);padding:2px 0 2px 13px;margin:16px 0;line-height:1.75}
#speed{display:block;width:100%;height:76px;cursor:crosshair}
.labels{font-size:12px}
#peak{color:var(--teal);padding:4px 5px;font-size:12px;border-color:transparent;background:transparent}
#peak:hover{text-decoration:underline}
.scroll{overflow-x:auto}
details{margin-bottom:16px}
summary{font-weight:650;font-size:15px;cursor:pointer}
summary::marker{color:var(--lime)}
details[open] summary{margin-bottom:12px}
#list button{border:0;background:none;padding:1px 0;color:var(--teal)}
#list tr.current{background:#c2f8700a}
#list button:hover{text-decoration:underline}
.note{margin:12px 0;line-height:1.9}
footer{padding:0 0 30px}
[hidden]{display:none!important}
@media(max-width:950px){.card{padding:14px}.grid{gap:12px}.legend{gap:6px}.legend .ramp{width:17%}
#replay{grid-template-columns:1fr 1fr}.controls{gap:6px}.metric b{margin-left:4px}.telemetry{gap:5px}}
@media(max-width:780px){main,nav{width:93%}.grid,#replay{grid-template-columns:1fr;gap:14px;margin:14px 0}
.metric{grid-template-columns:1fr 1fr;row-gap:16px;padding:14px 0}.metric div:nth-child(even){border:0}
.mark{display:none}.logo{font-size:19px}.logo svg{width:24px}nav .row{gap:7px}
nav{min-height:58px}.action{padding:7px 10px!important;font-size:12px!important}
.toolbar{margin:18px 0 14px;gap:12px}.selector{width:100%;gap:7px}#person{flex:1;min-width:100px;max-width:100%;width:0;padding:9px}
.segment button{padding:7px 10px}.legend .ramp{width:24%}.metric span{font-size:27px}
#replay .card:first-child{display:block}.telemetry .dim{font-size:12px}.card .between{margin-bottom:10px}}
@media(max-width:420px){.legend .ramp{width:17%}.legend{font-size:11px}.metric div{padding:0 12px}
.metric b{font-size:11px}.controls button,.controls select{padding:7px 8px}#play{min-width:68px}.logo{font-size:17px}.logo svg{width:19px}}
</style>
</head>
<body>
<header><nav>
  <div class="row">
    <div class="logo"><svg viewBox="0 0 32 26" aria-hidden="true"><path d="M10 1h7L7 25H0zM20 1h12l-2.5 6.2H17.4zM16 10h12l-2.6 6H13.5zM12.3 19h7l-2.5 6h-7z"/></svg>OFFBALL</div>
    <span class="mark" id="match"></span>
  </div>
  <div class="row">
    <a class="action" href="/" id="upload" hidden>换一份 CSV</a>
    <button id="download" class="action">导出数据 ↓</button>
  </div>
</nav></header>
<main>
  <section class="toolbar" id="top">
    <div><h1>球员跑动分析</h1><p class="dim" id="meta"></p></div>
    <div class="selector">
      <select id="person" aria-label="选择球员"></select>
      <div class="segment" aria-label="切换半场"><button id="h1">上半场</button><button id="h2">下半场</button></div>
      <a href="#replay" class="action">动态回放 ↓</a>
    </div>
  </section>
  <section class="metric" aria-label="所选半场的统计">
    <div><small>跑动距离</small><span id="distance"></span><b>米</b></div>
    <div><small>平均速度</small><span id="avg"></span><b>km/h</b></div>
    <div><small>最高段均速</small><span id="topSpeed"></span><b>km/h</b></div>
    <div><small>有效记录时长</small><span id="time"></span><b>分 / 秒</b></div>
  </section>
  <div class="grid">
    <section class="card">
      <div class="between"><h2>跑动轨迹</h2><button class="flat" id="zoom" aria-pressed="false">放大活动区</button></div>
      <canvas class="field" id="path" aria-label="所选球员的移动轨迹"></canvas>
      <div class="legend"><span class="pin">起点</span><span class="pin end">终点</span><span class="spacer"></span>早<i class="ramp"></i>晚</div>
    </section>
    <section class="card">
      <div class="between"><h2>活动热力图</h2><span class="dim">按记录时长加权</span></div>
      <canvas class="field" id="heat" aria-label="按时长加权的活动热力图"></canvas>
      <div class="legend">低<i class="ramp heat"></i>高<span class="spacer"></span>同一球员两半场共用色标</div>
    </section>
  </div>
  <div class="grid" id="replay">
    <section class="card">
      <div class="between"><h2>动态回放 <small id="who" class="accent"></small></h2>
        <label class="dim"><input type="checkbox" id="others">显示其他球员</label></div>
      <canvas class="field" id="live" aria-label="按时间回放球员位置"></canvas>
      <div class="telemetry">
        <span class="dim">当前时间段 <strong id="vNow"></strong></span>
        <span class="dim">累计距离 <strong id="dNow"></strong></span>
        <span class="dim" id="status"></span>
      </div>
      <input type="range" id="timeline" aria-label="回放时间" min="0" max="1" step="any" value="0">
      <div class="controls">
        <button class="main" id="play">▶ 播放</button>
        <button class="flat" id="rewind">重置</button>
        <span id="clock"></span><span class="spacer"></span>
        <select id="rate" aria-label="播放速度"><option value="1">1×</option><option value="5">5×</option>
          <option value="10">10×</option><option value="30" selected>30×</option><option value="60">60×</option></select>
        <button class="flat" id="gif">导出 GIF</button>
      </div>
      <small id="clipInfo" style="margin-top:10px" aria-live="polite"></small>
    </section>
    <section class="card">
      <div class="between"><h2>上下半场对比</h2><span class="dim" id="total"></span></div>
      <div class="scroll"><table><thead><tr><th>指标</th><th>上半场</th><th>下半场</th></tr></thead><tbody id="compare"></tbody></table></div>
      <p id="insight"></p>
      <div class="between"><h3 id="speedTitle">速度变化</h3><button id="peak">跳到最快一段 ↗</button></div>
      <canvas id="speed" aria-label="速度曲线，点击跳转回放"></canvas>
      <div class="labels"><span id="speedStart"></span><span>点击曲线定位回放</span><span id="speedEnd"></span></div>
    </section>
  </div>
  <details class="card" id="ranking"><summary>全场跑动距离排名 · 点击球员切换</summary>
    <div class="scroll"><table><thead><tr><th>球员</th><th>球队</th><th>上半场 (m)</th><th>下半场 (m)</th><th>总计 (m)</th><th>有效时长</th><th>均速 (km/h)</th></tr></thead><tbody id="list"></tbody></table></div>
  </details>
  <footer>
    <p class="note" id="quality"></p>
    <details class="card"><summary>计算方法与数据限制</summary>
    <p class="note">距离按 interval_distance_m 逐段相加，均速为总距离除以有效秒数再乘 3.6。最高段均速取 speed_kmh 的最大有效值，缺失处留空。冲刺按连续的 sprint_flag = 1 计为一段，标记不全时显示横线。</p>
    <p class="note">坐标以左下角为原点，向右为 X 正方向，向上为 Y 正方向。白线为示意。热力图以各采样点的区间秒数为权重，经高斯平滑显示相对密度。不同球员的色标独立。</p>
    <p class="note">每一行的时间为区间起点，坐标为区间终点。连续区间的定位点之间线性插值，段内里程按时间比例估算。首段或中断后第一段只有一个定位点，暂时保持该位置。空档不连线且不推算位置。回放轨迹保留最近 30 秒。数据不足以判断疲劳、受伤或战术原因。</p>
    </details>
  </footer>
</main>
<script type="application/json" id="data">__OFFBALL_DATA__</script>
<script>
"use strict";
const $ = id => document.getElementById(id);
const data = JSON.parse($("data").textContent);
const L = data.length_m, W = data.width_m, players = data.players;
const EPS = 1e-7, lime = "#cdff63", light = "#5de9d5";
let index = Math.max(0, players.findIndex(p => p.player_id === "P07"));
let half = 1, player, rows, stat, zone, heatmaps, zoom = false;
let now = 0, frame = 0, lastTime = 0, playing = false, liveBase, speedBase;
const fixed = x => x == null ? "—" : x.toFixed(2);
const halfName = h => h === 1 ? "上半场" : "下半场";
const nameOf = p => [p.team, p.jersey_number && p.jersey_number + " 号", p.player_id].filter(Boolean).join(" · ");
const stamp = s => [Math.floor(s / 60),Math.floor(s % 60)].map(v => String(v).padStart(2,"0")).join(":");
const limit = (x,lo,hi) => Math.max(lo,Math.min(hi,x));
const contiguous = (a,b) => b && Math.abs(b.t - a.t - a.dt) < EPS;
const getHalf = (p,h) => p.halves.find(s => s.half === h);
const full = {x:0, y:0, w:L, h:W};
const text = (id,value) => { $(id).textContent = value; };

// 1. 给画布设置高分辨率。所有坐标都来自米制场地，Y 轴向上。
function surface(id) {
  const canvas = id ? $(id) : document.createElement("canvas");
  const ratio = id ? Math.min(3, Math.max(2, window.devicePixelRatio || 1)) : 2;
  const w = id ? canvas.clientWidth : 704, h = id ? canvas.clientHeight : 352;
  canvas.width = Math.round(w * ratio);
  canvas.height = Math.round(h * ratio);
  const ctx = canvas.getContext("2d");
  ctx.scale(ratio,ratio);
  return {ctx,w,h};
}
function project(surface, box) {
  const {w,h} = surface;
  const scale = Math.min((w-24)/box.w, (h-22)/box.h);
  const x = v => w/2 + (v - box.x - box.w/2) * scale;
  const y = v => h/2 - (v - box.y - box.h/2) * scale;
  return {...surface,x,y,scale};
}
function activityBox() {
  let x0=L,x1=0,y0=W,y1=0;
  for (const pts of Object.values(data.tracks[index])) for (const p of pts) {
    x0=Math.min(x0,p.x); x1=Math.max(x1,p.x);
    y0=Math.min(y0,p.y); y1=Math.max(y1,p.y);
  }
  const k = Math.min(1, Math.max(.2,(x1-x0)/L+.12,(y1-y0)/W+.12));
  return {x:limit((x1+x0-k*L)/2,0,L*(1-k)), y:limit((y1+y0-k*W)/2,0,W*(1-k)), w:L*k, h:W*k};
}
function circle(c,x,y,r,fill,stroke,width=1) {
  c.beginPath();c.arc(x,y,r,0,Math.PI*2);
  if(fill){c.fillStyle=fill;c.fill()}
  if(stroke){c.strokeStyle=stroke;c.lineWidth=width;c.stroke()}
}
function line(c,x1,y1,x2,y2,color,width) {
  c.beginPath();c.moveTo(x1,y1);c.lineTo(x2,y2);c.strokeStyle=color;c.lineWidth=width;c.stroke();
}
function pitch(id,box,heat=null) {
  const g = project(surface(id),box);
  const {ctx:c,w,h,x,y,scale:s}=g;
  const l=x(0), r=x(L), top=y(W), bottom=y(0), fieldW=s*L, fieldH=s*W;
  c.fillStyle="#10282a";c.fillRect(0,0,w,h);
  c.save();
  c.beginPath();c.rect(l,top,fieldW,fieldH);c.clip();
  for(let j=0;j<12;j++){
    c.fillStyle=j%2 ? "#19473f" : "#17433d";
    c.fillRect(x(L*j/12),top,fieldW/12+.6,fieldH);
  }
  if(heat) {
    c.imageSmoothingEnabled=true;c.imageSmoothingQuality="high";
    c.drawImage(heat,l,top,fieldW,fieldH);
  }
  c.restore();
  const white=heat ? "#ecfffbbb" : "#dcf9ee9a", pen=Math.min(fieldH,fieldW/2);
  c.lineWidth=1.15;c.strokeStyle=white;
  c.strokeRect(l,top,fieldW,fieldH);
  line(c,x(L/2),top,x(L/2),bottom,white,1.1);
  circle(c,x(L/2),y(W/2),pen*.145,null,white,1.15);
  circle(c,x(L/2),y(W/2),1.7,white);
  for(const sign of [1,-1]){
    const e=sign===1 ? l : r, mid=y(W/2);
    c.strokeStyle=white;c.lineWidth=1.1;
    c.strokeRect(e,mid-pen*.28,sign*pen*.218,pen*.56);
    c.strokeRect(e,mid-pen*.127,sign*pen*.082,pen*.254);
    c.strokeRect(e,mid-pen*.075,-sign*Math.min(8,pen*.029),pen*.15);
    circle(c,e+sign*pen*.15,mid,1.55,white);
    const angle=sign===1?0:Math.PI;
    c.beginPath();c.arc(e+sign*pen*.15,mid,pen*.11,angle-.902,angle+.902);c.stroke();
    for(const edge of [top,bottom]){
      c.save();c.translate(e,edge);c.scale(sign,edge===top?1:-1);
      c.beginPath();c.arc(0,0,pen*.032,0,Math.PI/2);c.stroke();c.restore();
    }
  }
  return g;
}

// 2. 轨迹按半场时间变色。不得跨空档连接两个位置。
function drawPath() {
  const {ctx:c,x,y,w} = pitch("path",zoom?zone:full);
  c.lineCap="round";
  const first=rows[0],last=rows[rows.length-1];
  for(let i=1;i<rows.length;i++){
    const a=rows[i-1], b=rows[i];
    if(!contiguous(a,b))continue;
    const pct=(b.t-stat.start_s)/(stat.end_s-stat.start_s);
    const col="hsla("+(205-127*pct)+",92%,65%,.69)";
    line(c,x(a.x),y(a.y),x(b.x),y(b.y),col,Math.max(1.25,w/390));
  }
  circle(c,x(first.x),y(first.y),5,"#132b30","#fff",2.2);
  c.save();c.translate(x(last.x),y(last.y));c.rotate(Math.PI/4);
  c.fillStyle="#ff8c6b";c.fillRect(-4.5,-4.5,9,9);c.strokeStyle="#3a251c";c.lineWidth=1.4;
  c.strokeRect(-4.5,-4.5,9,9);c.restore();
}

// 3. 先把每段秒数放进网格，再横向、纵向各做一次高斯平滑。
function density(pts,n,m) {
  const raw=new Float32Array(n*m), tmp=new Float32Array(n*m), out=new Float32Array(n*m);
  for(const p of pts){
    const col=Math.round(p.x/L*(n-1)), row=Math.round((1-p.y/W)*(m-1));
    raw[row*n+col]+=p.dt;
  }
  function smooth(input,output,step,size,sigma){
    const R=Math.ceil(sigma*3), weights=[];
    for(let d=0;d<=R;d++) weights.push(Math.exp(-.5*(d/sigma)**2));
    for(let i=0;i<input.length;i++){
      const val=input[i];
      if(!val)continue;
      const pos=Math.floor(i/step)%size;
      for(let d=-Math.min(pos,R); d<=Math.min(size-1-pos,R); d++)
        output[i+d*step]+=val*weights[Math.abs(d)];
    }
  }
  const radius=Math.min(L,W)*.035;
  smooth(raw,tmp,1,n,Math.max(.8,n*radius/L));
  smooth(tmp,out,n,m,Math.max(.8,m*radius/W));
  return out;
}
function makeHeatmaps() {
  const n=480,m=Math.max(64,Math.min(600,Math.round(n*W/L)));
  const colors=[[20,60,66,0],[24,100,203,178],[13,208,198,228],
                [194,250,83,243],[255,170,51,250],[255,65,45,255]];
  const grids={}, maps={};
  let max=0;
  for(const [h,pts] of Object.entries(data.tracks[index])){
    grids[h]=density(pts,n,m);
    for(const v of grids[h])max=Math.max(max,v);
  }
  for(const [h,grid] of Object.entries(grids)){
    const canvas=document.createElement("canvas");canvas.width=n;canvas.height=m;
    const c=canvas.getContext("2d"), img=c.createImageData(n,m);
    for(let i=0;i<grid.length;i++){
      const v=5*Math.sqrt(grid[i]/max), k=Math.min(4,Math.floor(v));
      for(let j=0;j<4;j++)img.data[i*4+j]=colors[k][j]+(colors[k+1][j]-colors[k][j])*(v-k);
    }
    c.putImageData(img,0,0);maps[h]=canvas;
  }
  return maps;
}
function drawMaps(){
  drawPath();pitch("heat",zoom?zone:full,heatmaps[half]);
  const label=zoom?"恢复全场":"放大活动区";
  text("zoom",label);$("zoom").setAttribute("aria-pressed",String(zoom));
  $("zoom").disabled=zone.w>=L;
}

// 4. 时间查找用二分搜索。缺口期间不绘制虚构位置。
function locate(pts,t){
  let lo=0,hi=pts.length;
  while(lo<hi){const mid=(lo+hi)>>1;if(pts[mid].t<=t)lo=mid+1;else hi=mid}
  const i=lo-1,p=pts[i],previous=pts[i-1];
  if(!p)return null;
  const end=p.t+p.dt;
  if(t>=end && !(t===stat.end_s && Math.abs(end-t)<EPS))return null;
  const k=limit((t-p.t)/p.dt,0,1);
  const a=previous&&contiguous(previous,p)?previous:p;
  return {i,x:a.x+(p.x-a.x)*k,y:a.y+(p.y-a.y)*k,d:p.before+k*p.d,v:p.v};
}
function snapshot(g){
  const bg=document.createElement("canvas");
  bg.width=g.ctx.canvas.width;bg.height=g.ctx.canvas.height;
  bg.getContext("2d").drawImage(g.ctx.canvas,0,0);
  return {...g,bg};
}
function clearToBase(g){
  const c=g.ctx;
  c.save();c.setTransform(1,0,0,1,0,0);c.drawImage(g.bg,0,0);c.restore();
}
function speedCurve(){
  const g=surface("speed"),{ctx:c,w,h}=g;
  const x=t=>(t-stat.start_s)/(stat.end_s-stat.start_s)*w;
  const y=v=>h-6-(h-14)*v/(stat.peak_kmh||1);
  for(const k of [0,.5,1])line(c,0,7+(h-14)*k,w,7+(h-14)*k,"#334047",.8);
  c.lineWidth=1.2;
  for(let i=0;i<rows.length;i++){
    const p=rows[i],q=rows[i+1];
    if(p.v===null)continue;
    const l=x(p.t),r=x(p.t+p.dt),top=y(p.v);
    c.fillStyle="#52dfca34";c.fillRect(l,top,r-l,h-6-top);
    line(c,l,top,r,top,light,1.15);
    if(contiguous(p,q)&&q.v!==null)line(c,r,top,r,y(q.v),light,1.15);
  }
  return snapshot({...g,x,y});
}
function marker(g,p,label,fill,selected){
  const {ctx:c,x,y,w}=g;
  const r=selected ? 11 : (w>470?8:6);
  if(selected)circle(c,x(p.x),y(p.y),r+5,"#cdff6338",lime,1.1);
  circle(c,x(p.x),y(p.y),r,fill,selected?"#f5ffdf":"#edf6f3aa",1.3);
  c.textAlign="center";c.textBaseline="middle";c.fillStyle=selected?"#10241f":"#fff";
  c.font="bold "+(selected?12:9)+"px Arial";
  c.fillText(label,x(p.x),y(p.y)+.6,2*r-2);
}
function renderPositions(g,t){
  const {ctx:c,x,y}=g;clearToBase(g);
  if($("others").checked){
    players.forEach((pl,i)=>{
      if(i===index)return;
      const pts=data.tracks[i][half],p=pts&&locate(pts,t);
      if(p)marker(g,p,pl.jersey_number||pl.player_id,pl.team.includes("红")?"#d85851":pl.team.includes("蓝")?"#3181d9":pl.team===player.team?"#3181d9":"#d85851",false);
    });
  }
  const pos=locate(rows,t);
  if(pos){
    let prev=pos;
    c.lineCap="round";
    for(let i=pos.i-1;i>=0;i--){
      const a=rows[i],age=t-a.t-a.dt;
      if(age>30 || !contiguous(a,rows[i+1]))break;
      line(c,x(a.x),y(a.y),x(prev.x),y(prev.y),"rgba(205,255,99,"+(1-age/32)+")",3.3);
      prev=a;
    }
    marker(g,pos,player.jersey_number||player.player_id,lime,true);
  }
  return pos;
}
function paint(){
  const pos=renderPositions(liveBase,now);
  text("vNow",pos&&pos.v!==null?fixed(pos.v)+" km/h":"—");
  text("dNow",pos?fixed(pos.d)+" m":"—");
  text("status",pos?"X "+fixed(pos.x)+"  ·  Y "+fixed(pos.y)+" m":"此时段无记录");
  text("clock",stamp(now)+" / "+stamp(stat.end_s));
  $("timeline").value=now;
  clearToBase(speedBase);
  const cx=speedBase.x(now);
  line(speedBase.ctx,cx,0,cx,speedBase.h,lime,2);
  if(pos&&pos.v!==null)circle(speedBase.ctx,cx,speedBase.y(pos.v),3,lime);
}
function pause(){
  playing=false;cancelAnimationFrame(frame);text("play","▶ 播放");
}
function tick(time){
  if(!playing)return;
  now=Math.min(stat.end_s,now+Math.max(0,time-lastTime)/1000*Number($("rate").value));
  lastTime=time;paint();
  if(now>=stat.end_s)pause();
  else frame=requestAnimationFrame(tick);
}
function jump(t){
  now=limit(t,stat.start_s,stat.end_s);lastTime=performance.now();paint();
}
function redraw(){
  drawMaps();liveBase=snapshot(pitch("live",full));speedBase=speedCurve();paint();
}

// 5. 球员、半场和图表之间只共享一份选中状态。文本内容通过 textContent 写入。
function showComparison(){
  const a=getHalf(player,1), b=getHalf(player,2);
  text("total","合计 "+fixed(player.distance_m)+" 米");
  const body=$("compare");body.replaceChildren();
  for(const [name,format] of [
    ["距离 (m)",s=>fixed(s.distance_m)],["有效时长",s=>stamp(s.duration_s)],
    ["均速 (km/h)",s=>fixed(s.avg_kmh)],["最高段均速 (km/h)",s=>fixed(s.peak_kmh)],
    ["冲刺段数",s=>s.sprint_bouts??"—"],["速度缺失",s=>s.missing_speed+" 条"]
  ]){
    const tr=body.insertRow();tr.insertCell().textContent=name;
    for(const s of [a,b]){
      const cell=tr.insertCell();cell.textContent=s?format(s):"—";
      if(s===stat)cell.className="active";
    }
  }
  let description="只有一个半场的记录，无法比较上下半场。";
  if(a&&b){
    const delta=b.distance_m-a.distance_m;
    const diff=player.distance_change_pct;
    const percent=(diff!==null&&diff!==0)?"（"+Math.abs(diff).toFixed(2)+"%）":"";
    description=Math.abs(delta)<.005?"上下半场跑动距离相同（精确到厘米）。":
      "下半场比上半场"+(delta<0?"少":"多")+"跑了 "+fixed(Math.abs(delta))+" 米"+percent+"。";
    if(Math.abs(a.duration_s-b.duration_s)>EPS)
      description+="两个半场的有效时长不同，比较跑动强度时请参考均速。";
    else description+="两段有效记录各 "+stamp(a.duration_s)+"。";
  }
  text("insight",description);
}
function selectPlayer(i,h){
  pause();
  const changed=player!==players[i];
  index=i;player=players[i];
  half=getHalf(player,h)?h:player.halves[0].half;
  stat=getHalf(player,half);rows=data.tracks[i][half];now=stat.start_s;
  $("person").value=i;
  for(const n of [1,2]){
    const btn=$("h"+n);
    btn.disabled=!getHalf(player,n);btn.classList.toggle("on",n===half);
    btn.setAttribute("aria-pressed",String(n===half));
  }
  text("clipInfo","导出当前时间附近最多 60 秒的跑动片段，按约 6 倍速播放。");
  text("distance",fixed(stat.distance_m));text("avg",fixed(stat.avg_kmh));
  text("topSpeed",fixed(stat.peak_kmh));text("time",stamp(stat.duration_s));
  text("who"," · "+player.player_id+" / "+halfName(half));
  $("timeline").min=stat.start_s;$("timeline").max=stat.end_s;
  $("peak").disabled=stat.peak_start_s===null;
  text("speedTitle",halfName(half)+"速度 · km/h");text("speedStart",stamp(stat.start_s));
  text("speedEnd",stamp(stat.end_s));
  const step=rows.every(p=>p.dt===rows[0].dt)?"每 "+rows[0].dt+" 秒一条":"各段时长不等";
  text("quality",player.player_id+" · "+halfName(half)+"共 "+stat.samples+" 条记录，"+step+
    "。速度缺失 "+stat.missing_speed+" 条，时间中断 "+stat.gaps+" 处。回放中采样点之间的位置和段内里程为估算值。");
  if(changed){zone=activityBox();heatmaps=makeHeatmaps()}
  if(zone.w>=L)zoom=false;
  for(const tr of $("list").rows)tr.classList.toggle("current",Number(tr.dataset.index)===i);
  showComparison();redraw();
}
// 6. 离线导出 GIF。使用 256 色调色板并只编码帧间变化的矩形区域。
function gifWriter(w,h){
  const colors=[];
  for(let r=0;r<5;r++)for(let g=0;g<5;g++)for(let b=0;b<5;b++)colors.push([64*r,64*g,64*b].map(c=>Math.min(255,c)));
  const custom=["0c1317","10282a","19473f","17433d","a5b9bf","edf6f5","cdff63","52dfca",
    "2e4045","d85851","3181d9","14241f","698888","86a6a0","a2bdb7","365850",
    "ff8c6b","7bda9b","9ada72","60d9ce","2988bb","b2f340","308187","ffac34"];
  for(const hex of custom)colors.push([0,2,4].map(i=>parseInt(hex.slice(i,i+2),16)));
  const heatStops=[[24,69,62],[24,91,160],[14,193,183],[186,240,82],[250,168,51],[251,65,45]];
  for(let i=0;i<5;i++)for(let j=0;j<15;j++)
    colors.push(heatStops[i].map((v,k)=>Math.round(v+(heatStops[i+1][k]-v)*j/15)));
  for(let j=0;j<16;j++)
    colors.push([24,69,62].map((v,k)=>Math.round(v+([205,255,99][k]-v)*j/16)));
  while(colors.length<256){const k=(colors.length-240)*17;colors.push([k,k,k])}
  const cache=new Int16Array(262144).fill(-1);
  function nearest(r,g,b){
    const key=((r>>2)<<12)|((g>>2)<<6)|(b>>2);
    if(cache[key]>=0)return cache[key];
    let best=Infinity,num=0;
    for(let i=0;i<colors.length;i++){
      const v=colors[i],d=(r-v[0])**2+(g-v[1])**2+(b-v[2])**2;
      if(d<best){best=d;num=i}
    }
    cache[key]=num;return num;
  }
  const pair=n=>[n&255,n>>8], ascii=s=>Array.from(s,c=>c.charCodeAt(0));
  const out=[...ascii("GIF89a"),...pair(w),...pair(h),247,0,0,...colors.flat(),
    33,255,11,...ascii("NETSCAPE2.0"),3,1,0,0,0];
  const prev=new Uint8Array(w*h);
  let first=true;
  function add(rgba){
    let l=w,top=h,r=-1,bottom=-1;
    for(let i=0,j=0;i<prev.length;i++,j+=4){
      const code=nearest(rgba[j],rgba[j+1],rgba[j+2]);
      if(!first&&prev[i]===code)continue;
      prev[i]=code;
      const x=i%w,y=Math.floor(i/w);
      if(x<l)l=x;if(x>r)r=x;if(y<top)top=y;if(y>bottom)bottom=y;
    }
    if(r<0)l=top=r=bottom=0;
    first=false;
    out.push(33,249,4,4,10,0,0,0,44,...pair(l),...pair(top),...pair(r-l+1),...pair(bottom-top+1),0,8);
    // GIF 的 LZW 数据流，256 是清表码，257 为结束码。
    const dict=new Map(), bytes=[];
    let bits=9,next=258,pending=0,used=0,run=-1;
    function emit(code){
      pending|=code<<used;used+=bits;
      while(used>=8){bytes.push(pending&255);pending>>>=8;used-=8}
      if(next===(1<<bits)&&bits<12)bits++;
    }
    emit(256);
    for(let y=top;y<=bottom;y++)for(let x=l;x<=r;x++){
      const v=prev[y*w+x];
      if(run<0){run=v;continue}
      const key=run*256+v,found=dict.get(key);
      if(found!==undefined){run=found;continue}
      emit(run);
      if(next<4096)dict.set(key,next++);
      else{emit(256);dict.clear();bits=9;next=258}
      run=v;
    }
    emit(run);emit(257);if(used)bytes.push(pending&255);
    for(let i=0;i<bytes.length;i+=255){
      const chunk=bytes.slice(i,i+255);out.push(chunk.length,...chunk);
    }
    out.push(0);
  }
  return {add,finish:()=>new Blob([new Uint8Array([...out,59])],{type:"image/gif"})};
}
function download(file,name){
  const a=document.createElement("a");a.href=URL.createObjectURL(file);a.download=name;
  a.click();setTimeout(()=>URL.revokeObjectURL(a.href),30000);
}
async function makeClip(){
  pause();
  const button=$("gif"),info=$("clipInfo");
  button.disabled=true;document.querySelector("main").inert=true;
  try{
    const duration=Math.min(60,stat.end_s-stat.start_s);
    const begin=limit(now-duration/2,stat.start_s,stat.end_s-duration);
    const frameCount=Math.max(2,Math.round(duration/0.6));
    const outer=document.createElement("canvas");outer.width=1080;outer.height=514;
    const ctx=outer.getContext("2d",{willReadFrequently:true}),writer=gifWriter(outer.width,outer.height);
    const field=snapshot(pitch(null,full));
    const write=(str,x,y,size,color="#edf6f5",weight=500,align="left",width=500)=>{
      ctx.font=weight+" "+size+"px system-ui, 'Noto Sans CJK SC', sans-serif";
      ctx.fillStyle=color;ctx.textAlign=align;ctx.fillText(str,x,y,width);
    };
    const gray="#a5b9bf";
    ctx.fillStyle="#0c1317";ctx.fillRect(0,0,1080,514);
    write("OFFBALL",24,42,28,lime,900);
    write((player.jersey_number?player.jersey_number+" 号球员":player.player_id)+"    /    "+halfName(half),189,40,20,"#f4f9fb",600,"left",360);
    write((simulated?"模拟数据    ·    ":"")+"采样点间插值    ·    约 6× 回放",1056,40,17,gray,500,"right",480);
    write("跑动轨迹",752,88,17,"#e2ecec",700);
    write(fixed(stat.distance_m)+" m",1056,88,17,gray,500,"right",170);
    ctx.drawImage($("path"),752,104,304,152);
    write("活动热力图",752,306,17,"#e2ecec",700);
    write(stamp(stat.duration_s),1056,306,17,gray,500,"right");
    ctx.drawImage($("heat"),752,322,304,152);
    for(let fr=0;fr<frameCount;fr++){
      const t=begin+duration*fr/frameCount;
      const pos=renderPositions(field,t);
      ctx.drawImage(field.ctx.canvas,24,68,704,352);
      ctx.fillStyle="#0c1317";ctx.fillRect(24,427,704,80);
      ctx.fillStyle="#2e4045";ctx.fillRect(24,429,704,4);
      ctx.fillStyle=lime;ctx.fillRect(24,429,704*(fr+1)/frameCount,4);
      write(stamp(t),24,479,25,lime,700);
      write("段均速",196,478,16,gray);
      write(pos&&pos.v!==null?fixed(pos.v)+" km/h":"—",262,479,21,"#f4fafb",700,"left",214);
      write("累计距离",494,478,16,gray);
      write(pos?fixed(pos.d)+" m":"—",728,479,21,"#f4fafb",700,"right",157);
      writer.add(ctx.getImageData(0,0,1080,514).data);
      if(fr%5===0){button.textContent="导出 "+Math.round(100*fr/frameCount)+"%";await new Promise(resolve=>setTimeout(resolve,0))}
    }
    const filename="OFFBALL_"+player.player_id.replace(/[^a-z0-9_-]/ig,"_")+"_H"+half+"_"+Math.floor(begin)+"s.gif";
    download(writer.finish(),filename);
    info.textContent="已生成 "+stamp(begin)+" 至 "+stamp(begin+duration)+" 的回放片段。";
  } catch(err) {
    info.textContent="导出失败，请重试。"+err.message;
  } finally {
    button.disabled=false;button.textContent="导出 GIF";document.querySelector("main").inert=false;
  }
}

const simulated=/(^|[-_])(SIM|DEMO)([-_]|$)/i.test(data.match_id);
function init(){
  text("match",data.match_id);
  text("meta",(simulated?"模拟数据 · ":"")+
    players.length+" 名球员  ·  "+data.rows.toLocaleString("zh-CN")+" 条记录  ·  "+L+" × "+W+" 米");
  $("upload").hidden=!/^https?:$/.test(location.protocol)||location.pathname!=="/report";
  players.forEach((p,i)=>$("person").add(new Option(nameOf(p),i)));
  const order=players.map((p,i)=>({p,i})).sort((a,b)=>b.p.distance_m-a.p.distance_m);
  for(const [rank,{p,i}] of order.entries()){
    const tr=$("list").insertRow();tr.dataset.index=i;
    const btn=document.createElement("button");btn.textContent=(rank+1)+".  "+p.player_id;
    btn.onclick=()=>{selectPlayer(i,half);$("top").scrollIntoView()};
    tr.insertCell().append(btn);
    for(const v of [p.team||"—",fixed(getHalf(p,1)?.distance_m),fixed(getHalf(p,2)?.distance_m),
                    fixed(p.distance_m),stamp(p.duration_s),fixed(p.avg_kmh)])
      tr.insertCell().textContent=v;
  }
  $("person").onchange=e=>selectPlayer(Number(e.target.value),half);
  for(const n of [1,2])$("h"+n).onclick=()=>selectPlayer(index,n);
  $("zoom").onclick=()=>{zoom=!zoom;drawMaps()};
  $("play").onclick=()=>{
    if(playing)return pause();
    if(now>=stat.end_s)now=stat.start_s;
    playing=true;text("play","Ⅱ 暂停");lastTime=performance.now();frame=requestAnimationFrame(tick);
  };
  $("rewind").onclick=()=>{pause();jump(stat.start_s)};
  $("timeline").oninput=e=>jump(Number(e.target.value));
  $("others").onchange=paint;
  $("peak").onclick=()=>{pause();jump(stat.peak_start_s);$("replay").scrollIntoView({block:"nearest"})};
  $("speed").onclick=e=>{
    const rect=e.currentTarget.getBoundingClientRect();
    jump(stat.start_s+(e.clientX-rect.left)/rect.width*(stat.end_s-stat.start_s));
  };
  $("gif").onclick=makeClip;
  $("download").onclick=()=>{
    const {tracks,...summary}=data;
    const file=new Blob([JSON.stringify(summary,null,2)],{type:"application/json"});
    download(file,"analysis.json");
  };
  document.addEventListener("visibilitychange",()=>{if(document.hidden)pause()});
  selectPlayer(index,1);
  let timer;
  window.addEventListener("resize",()=>{clearTimeout(timer);timer=setTimeout(redraw,90)});
}
init();
</script>
</body>
</html>
'''


if __name__ == "__main__":
    main()
