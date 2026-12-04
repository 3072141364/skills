#!/usr/bin/env python3
"""思源「任务台账」CLI —— skill 内置的确定性封装。

走 SiYuan MCP 端点（streamable HTTP），只用标准库：

    SIYUAN_MCP_URL  MCP 地址（必需，如 https://<host>/mcp）
    SIYUAN_TOKEN    SiYuan API token（必需）

常用:
    task.py add -n "内容" -p P1 -b nio -a "收益" [-d 2026-11-20] [-e 对接人] [-s 周记]
    task.py list [--status 待办] [--p P0] [--b nio] [--week W46] [--limit 20]
    task.py next                       # 下周计划（待办+进行中，P0→P2）
    task.py due [--days 7]             # 快到期/已逾期
    task.py status <itemID> 进行中 [-o 搁置原因]
    task.py log <itemID> "进展一句话"   # 自动补日期，新行置顶
    task.py field <itemID> 任务收益 "…"
    task.py rm <itemID> --yes          # 删除不可逆，必须显式 --yes
    task.py weekly                     # 两段周报视图（进行中 / 本周完成）
    task.py keys                       # 自检 KEYS 与库里字段定义一致
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta, timezone

AV = "20261113175552-0ltn46e"
TZ = timezone(timedelta(hours=8))

KEYS = {
    "内容": "20261113175552-5cnivzr",
    "优先级": "20261113175552-hn4lxji",
    "归属": "20261113175552-fk6v7e8",
    "状态": "20261113175552-obnb483",
    "任务收益": "20261113175552-qz7j6o2",
    "deadline": "20261113175552-og24fsq",
    "对接人": "20261113175552-a52wjlz",
    "紧急度": "20261113175552-yhqlexc",
    "重要度": "20261113175552-a050v14",
    "搁置原因": "20261113175552-z2jkmnx",
    "来源": "20261113175552-fvm5z0g",
    "进展日志": "20261113175552-nqe1el0",
    "参考文档": "20261113175552-7tay95h",
    "周次": "20261115191421-7amhysm",
    "完成时间": "20261115213226-3v8o9vn",
    "项目": "20261115213227-pxjvrj9",
    "标签": "20261115213734-jdl6r9k",
}
BY_KEY = {v: k for k, v in KEYS.items()}

SELECTS = {
    "优先级": ["P0", "P1", "P2"],
    "归属": ["nio", "私人", "个人提升"],
    "状态": ["待办", "进行中", "完成", "搁置", "取消"],
    "紧急度": ["紧急", "一般", "不紧急"],
    "重要度": ["重要", "一般", "不重要"],
    "来源": ["周记", "会议", "领导", "自发", "其他"],
}
TEXTS = {"任务收益", "对接人", "搁置原因", "进展日志", "参考文档", "周次", "项目"}
PRIO_ORDER = {"P0": 0, "P1": 1, "P2": 2, "": 3}
STATUS_ORDER = {"进行中": 0, "待办": 1}


# --------------------------------------------------------------------------- mcp


class MCP:
    def __init__(self) -> None:
        self.url = os.environ.get("SIYUAN_MCP_URL") or ""
        self.token = os.environ.get("SIYUAN_TOKEN") or ""
        if not self.url:
            sys.exit("未设置 SIYUAN_MCP_URL（export SIYUAN_MCP_URL=https://<host>/mcp）")
        if not self.token:
            sys.exit("未设置 SIYUAN_TOKEN（export SIYUAN_TOKEN=…）")
        self.sid = None
        self._rpc(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-06-18",
                    "capabilities": {},
                    "clientInfo": {"name": "siyuan-tasks-cli", "version": "1.0"},
                },
            }
        )
        self._rpc({"jsonrpc": "2.0", "method": "notifications/initialized"})

    def _rpc(self, payload: dict) -> dict:
        headers = {
            "Authorization": f"Token {self.token}",
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }
        if self.sid:
            headers["Mcp-Session-Id"] = self.sid
        req = urllib.request.Request(self.url, data=json.dumps(payload).encode(), headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=40) as resp:
                self.sid = resp.headers.get("mcp-session-id") or self.sid
                body = resp.read().decode()
                sse = "text/event-stream" in (resp.headers.get("content-type") or "")
        except urllib.error.HTTPError as exc:
            sys.exit(f"MCP HTTP {exc.code}: {exc.read().decode()[:300]}")
        if not body.strip():
            return {}
        if sse:
            out: dict = {}
            for line in body.splitlines():
                if line.startswith("data:"):
                    out = json.loads(line[5:].strip())
            return out
        return json.loads(body)

    def call(self, tool: str, args: dict) -> dict:
        d = self._rpc(
            {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": tool, "arguments": args}}
        )
        result = d.get("result") or {}
        text = (result.get("content") or [{}])[0].get("text", "")
        if result.get("isError"):
            sys.exit(f"{tool} 失败: {text[:400]}")
        if isinstance(result.get("structuredContent"), dict):
            payload = result["structuredContent"]
        else:
            try:
                payload = json.loads(text)
            except (json.JSONDecodeError, TypeError):
                return {"text": text}
        # SiYuan MCP wraps every response as {action, data}.
        if isinstance(payload, dict) and "action" in payload and "data" in payload:
            return payload["data"] or {}
        return payload


_client: MCP | None = None


def client() -> MCP:
    """One MCP session per CLI run (initialize + session id are per-connection)."""
    global _client
    if _client is None:
        _client = MCP()
    return _client


# ----------------------------------------------------------------------- values


def split_tags(raw: str) -> list[str]:
    return [t.strip().lstrip("#") for t in re.split(r"[,，\s]+", raw or "") if t.strip().lstrip("#")]


def ensure_tag_options(tags: list[str]) -> None:
    """Add unknown tags as select options so the cell write is not rejected."""
    if not tags:
        return
    keys = client().call("database", {"action": "keys", "id": AV})
    existing: list[str] = []
    for key in keys.get("keys") or []:
        if key.get("name") == "标签":
            existing = [o.get("name", "") for o in key.get("options") or [] if o.get("name")]
            break
    missing = [t for t in tags if t not in existing]
    if missing:
        # key_update 的 options 是整段替换：带上旧选项，别把已有标签清掉。
        client().call(
            "database",
            {
                "action": "key_update",
                "id": AV,
                "keyID": KEYS["标签"],
                "config": {"options": [{"name": t} for t in existing + missing]},
            },
        )


def cell_value(field: str, raw) -> dict:
    if field == "标签":
        tags = split_tags(raw)
        ensure_tag_options(tags)
        return {"mSelect": [{"content": t} for t in tags]}
    if field in SELECTS:
        if raw not in SELECTS[field]:
            sys.exit(f"{field} 不接受 '{raw}'，可选: {'/'.join(SELECTS[field])}")
        return {"mSelect": [{"content": raw}]}
    if field in ("deadline", "完成时间"):
        return {"date": {"content": epoch_ms(raw), "isNotEmpty": True}}
    return {"text": {"content": raw}}


def epoch_ms(raw: str) -> int:
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})(?:[ T](\d{2}):(\d{2}))?", raw.strip())
    if not m:
        sys.exit(f"deadline 需为 YYYY-MM-DD[ HH:MM]，收到 '{raw}'")
    y, mo, d, hh, mm = m.groups()
    return int(datetime(int(y), int(mo), int(d), int(hh or 0), int(mm or 0), tzinfo=TZ).timestamp() * 1000)


def cell_plain(cell: dict):
    """把 render 的 cell 值拍平成 python 值。"""
    v = cell.get("value") or {}
    kind = v.get("type")
    if kind in ("select", "mSelect"):
        return " ".join(x.get("content", "") for x in (v.get("mSelect") or [])).strip()
    if kind == "text":
        return (v.get("text") or {}).get("content", "")
    if kind == "block":
        return (v.get("block") or {}).get("content", "")
    if kind in ("date", "created"):
        got = v.get(kind) or {}
        return got.get("formattedContent", "") if got.get("isNotEmpty") else ""
    return ""


# ------------------------------------------------------------------------- rows


def fetch_rows() -> list[dict]:
    """database.render returns rows under data.view (rowCount too)."""
    rows: list[dict] = []
    page = 1
    while True:
        data = client().call("database", {"action": "render", "id": AV, "page": page, "pageSize": 50})
        view = data.get("view") or {}
        batch = data.get("rows") or view.get("rows") or []
        total = data.get("rowCount") or view.get("rowCount") or 0
        if not batch:
            return rows
        rows.extend(to_row(r) for r in batch)
        if len(rows) >= total:
            return rows
        page += 1


def to_row(row: dict) -> dict:
    out = {"id": row.get("id", ""), "raw": {}}
    for cell in row.get("cells") or []:
        key = (cell.get("value") or {}).get("keyID")
        name = BY_KEY.get(key)
        if name:
            out[name] = cell_plain(cell)
            out["raw"][name] = cell.get("value")
    return out


PRIO_EMOJI = {"P0": "🚨", "P1": "⚠️", "P2": "🔹"}
STATUS_EMOJI = {"进行中": "▶️"}


def item_line(row: dict, with_id: bool = False, extra: str = "") -> str:
    """One screen line per task: `· [id] ▶️ 🚨 P0 content（👤x，⏰d，↩W46）`."""
    prio = row.get("优先级") or ""
    mark = STATUS_EMOJI.get(row.get("状态") or "", "")
    tag = " ".join(x for x in (PRIO_EMOJI.get(prio, ""), prio) if x)
    head = "·"
    if with_id and row.get("id"):
        head += f" [{row['id']}]"
    tags = " ".join(f"#{t}" for t in (row.get("标签") or "").split()) if row.get("标签") else ""
    body = " ".join(x for x in (head, mark, tag, " ".join((row.get("内容") or "").split()), tags) if x)
    tail = "，".join(
        x
        for x in (
            f"👤{row.get('对接人')}" if row.get("对接人") else "",
            f"⏰{row.get('deadline')}" if row.get("deadline") else "",
            extra,
        )
        if x
    )
    return body + (f"（{tail}）" if tail else "")


def parse_deadline(text: str):
    m = re.match(r"(\d{4})年(\d{1,2})月(\d{1,2})日", text or "")
    if not m:
        return None
    return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))


def sort_key(row: dict):
    """Priority, then status; Python's stable sort keeps the ledger order for ties."""
    return (PRIO_ORDER.get(row.get("优先级", ""), 9), STATUS_ORDER.get(row.get("状态", ""), 9))


def current_week() -> str:
    return f"W{date.today().isocalendar()[1]}"


def next_week() -> str:
    return f"W{(date.today() + timedelta(days=7)).isocalendar()[1]}"


# ---------------------------------------------------------------------- commands


def cmd_add(a) -> None:
    missing = [flag for flag, val in (("-p", a.p), ("-b", a.b)) if not val]
    if missing:
        sys.exit(f"缺必填: {', '.join(missing)}（优先级 P0/P1/P2、归属 nio/私人/个人提升 必须问清再建）")
    if a.b == "nio" and not a.a:
        sys.exit("归属=nio 的任务必须写「任务收益」(-a)，先问用户收益是什么")
    if a.r and "|" not in a.r:
        sys.exit("参考文档要「标题 | URL」，只给 URL 时先问这链接是什么文档")

    values = [{"keyID": KEYS["状态"], "value": {"mSelect": [{"content": a.status}]}}]
    for field, val in (
        ("优先级", a.p),
        ("归属", a.b),
        ("任务收益", a.a),
        ("对接人", a.e),
        ("紧急度", a.g),
        ("重要度", a.i),
        ("来源", a.s),
        ("参考文档", a.r),
        ("搁置原因", a.o),
        ("项目", a.proj),
        ("标签", a.tags),
    ):
        if val:
            values.append({"keyID": KEYS[field], "value": cell_value(field, val)})
    if a.d and a.d != "待定":
        values.append({"keyID": KEYS["deadline"], "value": cell_value("deadline", a.d)})
    week = a.w or current_week()
    values.append({"keyID": KEYS["周次"], "value": {"text": {"content": week}}})

    similar = [r for r in fetch_rows() if r.get("状态") in ("待办", "进行中") and _same_task(r.get("内容", ""), a.n)]
    if similar:
        print("⚠️ 已有相近的未完成任务，确认不是重复建：")
        for row in similar[:3]:
            print("  " + item_line(row, with_id=True))

    data = client().call(
        "database",
        {"action": "items_add", "id": AV, "items": [{"detached": True, "content": a.n, "values": values}]},
    )
    ids = data.get("itemIDs") or []
    # 三行回执：够看，又不用让 agent 自己拼表格（纯文本通道不渲染 markdown 表）
    due = a.d if a.d and a.d != "待定" else "待定"
    print(f"✅ 已建 {a.p} · {a.b} · {week} · {a.status}")
    print(f"   {a.n}")
    print(f"   deadline {due} · {ids[0] if ids else '?'}")


def _norm(text: str) -> str:
    return "".join(ch for ch in (text or "").lower() if ch.isalnum())


def _same_task(a: str, b: str) -> bool:
    """Cheap duplicate check: same normalized text, or a long shared prefix."""
    na, nb = _norm(a), _norm(b)
    if not na or not nb:
        return False
    if na == nb:
        return True
    shorter = min(len(na), len(nb))
    return shorter >= 12 and na[:12] == nb[:12]


def cmd_show(a) -> None:
    """Full detail of one task (all fields + every log line)."""
    row = _row_or_exit(a.item)
    out = [item_line(row, with_id=True)]
    for label in ("优先级", "状态", "归属", "项目", "标签", "周次", "deadline", "完成时间", "对接人", "任务收益", "来源", "紧急度", "重要度", "搁置原因", "参考文档"):
        value = row.get(label)
        if value:
            out.append(f"  {label}: {value}")
    log = row.get("进展日志") or ""
    out.append("  进展日志:" if log else "  进展日志: （空）")
    out += [f"    {line}" for line in log.splitlines() if line.strip()]
    print("\n".join(out))


def cmd_list(a) -> None:
    rows = fetch_rows()
    if a.status:
        rows = [r for r in rows if r.get("状态") == a.status]
    if a.p:
        rows = [r for r in rows if r.get("优先级") == a.p]
    if a.b:
        rows = [r for r in rows if r.get("归属") == a.b]
    if a.week:
        rows = [r for r in rows if r.get("周次") == a.week]
    if a.tag:
        rows = [r for r in rows if a.tag in (r.get("标签") or "").split()]
    if not a.all:
        # 默认只看最近 8 周，历史行用 --all
        floor = int(current_week()[1:]) - 8
        rows = [r for r in rows if (week_no(r.get("周次", "")) or floor) >= floor]
    rows.sort(key=sort_key)
    if a.limit:
        rows = rows[: a.limit]
    if not rows:
        print("(没有匹配的任务)")
        return
    print(f"{len(rows)} 条：")
    for row in rows:
        print(item_line(row, with_id=True))


def cmd_next(_a) -> None:
    rows = [r for r in fetch_rows() if r.get("状态") in ("待办", "进行中")]
    rows.sort(key=sort_key)
    week = next_week()
    print(f"下周计划（{week}，待办+进行中，P0→P2）：共 {len(rows)} 条")
    for row in rows:
        print(item_line(row, with_id=True))


def cmd_due(a) -> None:
    today = date.today()
    soon = today + timedelta(days=a.days)
    buckets: dict[str, list] = {"已逾期": [], "即将到期": [], "无 deadline": []}
    for row in fetch_rows():
        if row.get("状态") in ("完成", "取消", "搁置"):  # 搁置是主动挂起，不该天天提醒
            continue
        due = parse_deadline(row.get("deadline", ""))
        if due is None:
            buckets["无 deadline"].append(row)
        elif due < today:
            buckets["已逾期"].append((due, row))
        elif due <= soon:
            buckets["即将到期"].append((due, row))

    def dump(title: str, items) -> None:
        if not items:
            return
        print(f"\n## {title}（{len(items)}）")
        for item in items:
            if isinstance(item, tuple):
                due, row = item
                print(f"{due.isoformat()}  {item_line(row, with_id=True)}")
            else:
                print(item_line(item, with_id=True))

    print(f"deadline 扫描：今天 {today.isoformat()}，窗口 {a.days} 天")
    buckets["已逾期"].sort(key=lambda t: t[0])
    buckets["即将到期"].sort(key=lambda t: t[0])
    buckets["无 deadline"].sort(key=sort_key)
    dump("已逾期", buckets["已逾期"])
    dump("即将到期", buckets["即将到期"])
    if not buckets["已逾期"] and not buckets["即将到期"]:
        print("窗口内没有到期任务。")
    if a.show_empty:
        dump("无 deadline", buckets["无 deadline"])


def _row_or_exit(item_id: str) -> dict:
    for row in fetch_rows():
        if row["id"] == item_id:
            return row
    sys.exit(f"找不到任务 {item_id}（用 task.py list 查 itemID）")


def cmd_status(a) -> None:
    row = _row_or_exit(a.item)
    updates = [{"itemID": a.item, "keyID": KEYS["状态"], "value": cell_value("状态", a.status)}]
    if a.status in ("搁置", "取消"):
        reason = a.o or row.get("搁置原因")
        if not reason:
            sys.exit(f"状态={a.status} 需要填原因（-o \"原因\"）")
        updates.append({"itemID": a.item, "keyID": KEYS["搁置原因"], "value": cell_value("搁置原因", reason)})
    completing = a.status == "完成" and row.get("状态") != "完成"
    if completing:
        updates.append(
            {"itemID": a.item, "keyID": KEYS["完成时间"], "value": cell_value("完成时间", date.today().isoformat())}
        )
        # 完成时间字段之外再留一条日志，追溯用（谁在什么时候关的）。
        old = row.get("进展日志") or ""
        note = f"{date.today().isoformat()} 完成"
        updates.append(
            {"itemID": a.item, "keyID": KEYS["进展日志"], "value": cell_value("进展日志", note + ("\n" + old if old else ""))}
        )
    client().call("database", {"action": "items_update", "id": AV, "updates": updates})
    print(f"{a.item} 状态 {row.get('状态') or '空'} → {a.status}")
    if completing:
        print(f"  完成时间已写入 {date.today().isoformat()}，并追加日志")


def cmd_log(a) -> None:
    row = _row_or_exit(a.item)
    line = a.text if re.match(r"\d{4}-\d{2}-\d{2}", a.text) else f"{date.today().isoformat()} {a.text}"
    old = row.get("进展日志", "")
    new = line + ("\n" + old if old else "")
    client().call(
        "database",
        {
            "action": "items_update",
            "id": AV,
            "updates": [{"itemID": a.item, "keyID": KEYS["进展日志"], "value": cell_value("进展日志", new)}],
        },
    )
    print(f"已追加进展: {line}")
    if old:
        print(f"  （原有 {len(old.splitlines())} 行日志保留在其后）")


def cmd_field(a) -> None:
    if a.field not in KEYS:
        sys.exit(f"未知字段 '{a.field}'，可选: {', '.join(KEYS)}")
    if a.field in ("内容", "状态", "完成时间"):
        sys.exit(f"{a.field} 不能这样改（内容用 add 新建，状态用 status，完成时间由 status 完成 自动写）")
    row = _row_or_exit(a.item)
    client().call(
        "database",
        {
            "action": "items_update",
            "id": AV,
            "updates": [{"itemID": a.item, "keyID": KEYS[a.field], "value": cell_value(a.field, a.value)}],
        },
    )
    print(f"{a.item} {a.field}: {row.get(a.field) or '空'} → {a.value}")


def cmd_rm(a) -> None:
    row = _row_or_exit(a.item)
    if not a.yes:
        print("将删除（不可逆）:")
        print(item_line(row, with_id=True))
        sys.exit("确认后加 --yes 再执行")
    client().call("database", {"action": "item_remove", "id": AV, "itemIDs": [a.item]})
    print(f"已删除 {a.item}: {row.get('内容', '')[:40]}")


def week_range(today: date) -> tuple[date, date]:
    start = today - timedelta(days=today.isoweekday() - 1)
    return start, start + timedelta(days=6)


def short(text: str, limit: int) -> str:
    """One screen-friendly line: collapse whitespace, truncate cleanly."""
    flat = " ".join((text or "").split())
    if len(flat) <= limit:
        return flat
    cut = flat[: limit - 1]
    for opener, closer in (("（", "）"), ("(", ")")):
        if cut.count(opener) > cut.count(closer):
            cut = cut[: cut.rfind(opener)]
    return cut.rstrip(" ，,、·-—（(") + "…"


def log_date(line: str):
    """``2026-11-15 进展…`` -> date (进展日志 lines use ISO prefixes)."""
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", line.strip())
    return date(int(m.group(1)), int(m.group(2)), int(m.group(3))) if m else None


def in_week(row: dict, start: date, end: date) -> bool:
    for line in (row.get("进展日志") or "").splitlines():
        found = log_date(line)
        if found and start <= found <= end:
            return True
    return False


def week_no(label: str) -> int | None:
    """'W46' -> 46; anything else -> None (missing/unknown week)."""
    m = re.fullmatch(r"W(\d{1,2})", (label or "").strip().upper())
    return int(m.group(1)) if m else None


def cmd_close(a) -> None:
    """Mark every task from before ``--before`` (default: this week) as 完成."""
    cutoff = week_no(a.before) if a.before else int(current_week()[1:])
    if cutoff is None:
        sys.exit(f"--before 需要周次，如 W45，收到 '{a.before}'")
    stale, blocked, unknown = [], [], []
    for row in fetch_rows():
        week = week_no(row.get("周次", ""))
        if week is None:
            if row.get("状态") in ("待办", "进行中"):
                unknown.append(row)
            continue
        if week >= cutoff:
            continue
        if row.get("状态") in ("待办", "进行中"):
            stale.append(row)
        elif row.get("状态") == "搁置":
            blocked.append(row)

    print(f"清理口径：周次 < W{cutoff}（即上周及更早），状态 待办/进行中 → 完成")
    if stale:
        print(f"\n将标记完成（{len(stale)}）：")
        for row in sorted(stale, key=lambda r: (week_no(r.get("周次", "")) or 0, r.get("id", ""))):
            print(f"  {row.get('周次')} {row.get('状态')} · {short(row.get('内容', ''), 34)}")
    else:
        print("\n没有需要标记的待办/进行中任务。")
    if blocked:
        print(f"\n搁置未动（{len(blocked)}，要一起标完成加 --include-blocked）：")
        for row in blocked:
            print(f"  {row.get('周次')} · {short(row.get('内容', ''), 34)}")
    if unknown:
        print(f"\n无周次、跳过（{len(unknown)}）：")
        for row in unknown:
            print(f"  [{row['id']}] · {short(row.get('内容', ''), 34)}")

    targets = stale + (blocked if a.include_blocked else [])
    if not a.yes:
        if targets:
            print(f"\n预览模式，未写入。确认后加 --yes（会改 {len(targets)} 行）。")
        return

    if not targets:
        print("\n无可写行。")
        return
    stamp = date.today().isoformat()
    updates = []
    for row in targets:
        note = f"{stamp} 收尾：批量标记完成（原状态 {row.get('状态') or '空'}，周次 {row.get('周次') or '空'}）"
        old = row.get("进展日志") or ""
        updates.append({"itemID": row["id"], "keyID": KEYS["状态"], "value": cell_value("状态", "完成")})
        updates.append(
            {"itemID": row["id"], "keyID": KEYS["完成时间"], "value": cell_value("完成时间", stamp)}
        )
        updates.append(
            {
                "itemID": row["id"],
                "keyID": KEYS["进展日志"],
                "value": cell_value("进展日志", note + ("\n" + old if old else "")),
            }
        )
    client().call("database", {"action": "items_update", "id": AV, "updates": updates})
    after = {row["id"]: row.get("状态") for row in fetch_rows()}
    done = sum(1 for row in targets if after.get(row["id"]) == "完成")
    print(f"\n已标记完成 {done}/{len(targets)} 行，并各追一条收尾日志。")
    if done != len(targets):
        print("  未全部生效，跑 weekly 复核。")


def week_dates(label: str, today: date) -> tuple[date, date]:
    """'W47' -> (monday, sunday) of that ISO week in the current ISO year."""
    m = re.fullmatch(r"W(\d{1,2})", (label or "").strip().upper())
    if not m:
        sys.exit(f"--week 需要 Wnn，如 W47，收到 '{label}'")
    week = int(m.group(1))
    for year in (today.isocalendar()[0], today.isocalendar()[0] + 1):
        try:
            start = date.fromisocalendar(year, week, 1)
        except ValueError:
            continue
        return start, start + timedelta(days=6)
    sys.exit(f"没有第 {week} 周")


def cmd_weekly(a) -> None:
    """Two sections only — 进行中 / 本周完成 — with full, untruncated content."""
    today = date.today()
    if getattr(a, "week", None):
        start, end = week_dates(a.week, today)
        week = a.week.strip().upper()
    else:
        start, end = week_range(today)
        week = f"W{today.isocalendar()[1]}"

    rows = fetch_rows()
    doing = sorted((r for r in rows if r.get("状态") in ("待办", "进行中")), key=sort_key)
    def finished_in_week(row: dict) -> bool:
        if row.get("状态") != "完成":
            return False
        stamp = parse_deadline(row.get("完成时间", ""))
        if stamp:
            return start <= stamp <= end
        # 老数据没有完成时间：退回 周次 / 日志日期 推断
        return week_no(row.get("周次", "")) == week_no(week) or in_week(row, start, end)

    done = sorted((r for r in rows if finished_in_week(r)), key=sort_key)

    out = [f"📊 {week} 周报 · {start:%m/%d}–{end:%m/%d}", ""]

    out.append(f"🚧 进行中（{len(doing)}）")
    out += [
        item_line(r, extra=f"↩{r['周次']}" if r.get("周次") and week_no(r["周次"]) != week_no(week) else "")
        for r in doing
    ] or ["（无）"]
    out.append("")

    out.append(f"✅ 本周完成（{len(done)}）")
    out += [item_line(r) for r in done] or ["（无）"]

    print("\n".join(out))


def cmd_keys(_a) -> None:
    """校验脚本 KEYS 与数据库实际字段定义是否一致（防 avID/字段被改过）。"""
    keys = client().call("database", {"action": "keys", "id": AV})
    real = {k.get("name"): k for k in keys.get("keys") or []}
    problems = 0
    for name, kid in KEYS.items():
        rk = real.get(name)
        if rk is None:
            print(f"⚠️ 脚本有、库里没有: {name}（{kid}）")
            problems += 1
        elif rk.get("id") != kid:
            print(f"⚠️ keyID 不一致: {name} 脚本 {kid} / 库 {rk.get('id')}")
            problems += 1
    # created/updated 是 SiYuan 行级系统字段（创建/更新时间），脚本不管理，跳过。
    SYSTEM_TYPES = {"created", "updated"}
    for name, rk in real.items():
        if rk.get("type") in SYSTEM_TYPES:
            continue
        if name not in KEYS:
            print(f"⚠️ 库有、脚本没: {name}（{rk.get('id')}）")
            problems += 1
    if problems:
        sys.exit(f"共 {problems} 处不一致——先同步 task.py 的 KEYS 与 SKILL.md 字段表，再继续")
    print(f"✅ 台账 {AV} 的 {len(KEYS)} 个字段与脚本 KEYS 一致（keyID 全对）")


# --------------------------------------------------------------------------- main


def main() -> None:
    ap = argparse.ArgumentParser(description="思源任务台账 CLI")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("add", help="建任务")
    p.add_argument("-n", required=True, help="一句话内容")
    p.add_argument("-p", help="优先级 P0/P1/P2")
    p.add_argument("-b", help="归属 nio/家庭/个人提升")
    p.add_argument("-a", help="任务收益（归属=nio 必填）")
    p.add_argument("-d", help="deadline YYYY-MM-DD 或 待定")
    p.add_argument("-e", help="对接人")
    p.add_argument("-g", help="紧急度")
    p.add_argument("-i", help="重要度")
    p.add_argument("-s", default="周记", help="来源 周记/会议/领导/自发/其他（默认 周记）")
    p.add_argument("-r", help="参考文档 '标题|URL'")
    p.add_argument("-o", help="搁置原因")
    p.add_argument("--proj", help="项目/模块（可选，如 adsim / model-mil / 平台侧）")
    p.add_argument("-t", "--tags", help="标签，逗号分隔（可选，如 等外部,快赢）")
    p.add_argument("-w", help="周次，默认当前周")
    p.add_argument("--status", default="待办")
    p.set_defaults(fn=cmd_add)

    p = sub.add_parser("list", help="列任务（默认最近 8 周）")
    p.add_argument("--status")
    p.add_argument("--p")
    p.add_argument("--b")
    p.add_argument("--week")
    p.add_argument("--tag", help="按标签过滤")
    p.add_argument("--all", action="store_true", help="含 8 周前的历史行")
    p.add_argument("--limit", type=int, default=30)
    p.set_defaults(fn=cmd_list)

    sub.add_parser("next", help="下周计划").set_defaults(fn=cmd_next)
    p = sub.add_parser("due", help="deadline 预警")
    p.add_argument("--days", type=int, default=7)
    p.add_argument("--show-empty", action="store_true", help="附带列出无 deadline 的未完成项")
    p.set_defaults(fn=cmd_due)

    p = sub.add_parser("status", help="改状态")
    p.add_argument("item")
    p.add_argument("status", choices=SELECTS["状态"])
    p.add_argument("-o", help="搁置/取消原因")
    p.set_defaults(fn=cmd_status)

    p = sub.add_parser("log", help="追加进展")
    p.add_argument("item")
    p.add_argument("text")
    p.set_defaults(fn=cmd_log)

    p = sub.add_parser("field", help="改任意字段")
    p.add_argument("item")
    p.add_argument("field")
    p.add_argument("value")
    p.set_defaults(fn=cmd_field)

    p = sub.add_parser("rm", help="删任务")
    p.add_argument("item")
    p.add_argument("--yes", action="store_true")
    p.set_defaults(fn=cmd_rm)

    p = sub.add_parser("show", help="看单条任务的全部字段与日志")
    p.add_argument("item")
    p.set_defaults(fn=cmd_show)

    p = sub.add_parser("close", help="把本周之前未完成的任务批量标成完成")
    p.add_argument("--before", help="周次分界，默认本周（如 W45 → 清理 W45 及更早）")
    p.add_argument("--include-blocked", action="store_true", help="搁置的也标完成")
    p.add_argument("--yes", action="store_true", help="真正写入（默认只预览）")
    p.set_defaults(fn=cmd_close)

    p = sub.add_parser("weekly", help="周报（进行中 / 本周完成，内容不截断）")
    p.add_argument("--week", help="目标周次，如 W47；默认本周")
    p.set_defaults(fn=cmd_weekly)

    p = sub.add_parser("keys", help="自检：脚本 KEYS 与库里字段 keyID 是否一致")
    p.set_defaults(fn=cmd_keys)

    args = ap.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
