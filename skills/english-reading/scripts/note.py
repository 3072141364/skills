#!/usr/bin/env python3
"""英语学习笔记 CLI —— English Learning 笔记本（精读 / 生词本）的确定性封装。

走 SiYuan MCP 端点（streamable HTTP），只用标准库：

    SIYUAN_MCP_URL  MCP 地址（必需，如 https://<host>/mcp）
    SIYUAN_TOKEN    SiYuan API token（必需）

命令:
    note.py resolve jingdu [--date YYYY-MM-DD]   # 本周精读文档，不存在则建（打印 id/title/week）
    note.py resolve vocab  [--date YYYY-MM-DD]   # 本月单词本文档，不存在则建（打印 id/title/month）
    note.py has <docID> <关键词>                  # 文档内是否已有含该关键词的块（归档前查重）
    note.py append <docID> [--data "…"]          # 追加 markdown 到文档（默认从 stdin 读）
    note.py check                                 # 环境变量 + 端点自检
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

BOX = "20261201145816-gux47u6"          # English Learning 笔记本
TZ = timezone(timedelta(hours=8))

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
                    "clientInfo": {"name": "english-reading-cli", "version": "1.0"},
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
        if isinstance(payload, dict) and "action" in payload and "data" in payload:
            return payload["data"] or {}
        return payload


_client: MCP | None = None


def client() -> MCP:
    global _client
    if _client is None:
        _client = MCP()
    return _client


# --------------------------------------------------------------------------- 纯函数


def parse_date(s: str) -> date:
    try:
        return date.fromisoformat(s)
    except ValueError:
        sys.exit(f"日期格式错误: {s}（应为 YYYY-MM-DD）")


def today() -> date:
    return datetime.now(TZ).date()


def week_of(d: date) -> tuple[int, int]:
    iso = d.isocalendar()
    return iso[0], iso[1]


def week_range(d: date) -> tuple[date, date]:
    """ISO 周：周一到周日。"""
    iso = d.isocalendar()
    monday = d - timedelta(days=iso[2] - 1)
    return monday, monday + timedelta(days=6)


def week_label(d: date) -> str:
    y, w = week_of(d)
    return f"{y}-W{w}"


def week_dates(d: date) -> str:
    """周日期区间，如 (11/30–12/06)。"""
    monday, sunday = week_range(d)
    return f"({monday.strftime('%m/%d')}–{sunday.strftime('%m/%d')})"


def target_title(kind: str, d: date) -> str:
    if kind == "jingdu":
        return f"{week_label(d)} -资讯精读"
    if kind == "vocab":
        return f"{d.year}-{d.month:02d} 单词本"
    sys.exit(f"未知文档类型: {kind}（jingdu | vocab）")


def _q(s: str) -> str:
    """SQL 字符串转义。"""
    return s.replace("'", "''")


# --------------------------------------------------------------------------- SiYuan 操作


def find_doc(title: str) -> str | None:
    """按 hPath 精确找文档，返回 docID 或 None。"""
    stmt = (
        f"SELECT id FROM blocks WHERE type='d' AND box='{_q(BOX)}' "
        f"AND hpath='{_q('/' + title)}' LIMIT 1"
    )
    data = client().call("sql", {"action": "query", "stmt": stmt})
    rows = data.get("rows") if isinstance(data, dict) else (data or [])
    if not rows:
        return None
    return rows[0].get("id") if isinstance(rows[0], dict) else rows[0][0]


def create_doc(title: str, markdown: str) -> str:
    """在 English Learning 笔记本根下建文档，返回 docID。"""
    args = {"action": "create", "notebook": BOX, "parentID": "", "title": title}
    if markdown:
        args["markdown"] = markdown
    data = client().call("document", args)
    if isinstance(data, dict):
        for k in ("id", "docID", "blockID"):
            if data.get(k):
                return data[k]
        m = re.search(r"\b(\d{14}-[a-z0-9]{7})\b", data.get("text", ""))
        if m:
            return m.group(1)
    if isinstance(data, str) and len(data) == 22:
        return data
    sys.exit(f"建文档失败: {json.dumps(data, ensure_ascii=False)[:300]}")


def append_markdown(doc_id: str, markdown: str) -> str:
    """把 markdown 追加到文档末尾，返回新块 id。"""
    if not markdown.strip():
        sys.exit("追加内容为空")
    data = client().call(
        "block",
        {"action": "append", "data": markdown, "dataType": "markdown", "parentID": doc_id},
    )
    if isinstance(data, dict):
        for k in ("id", "blockID"):
            if data.get(k):
                return data[k]
    if isinstance(data, list) and data:
        first = data[0]
        return first.get("id", "") if isinstance(first, dict) else str(first)
    return ""


def has_keyword(doc_id: str, kw: str) -> dict | None:
    """文档内是否已有含该关键词的块。"""
    if not kw.strip():
        sys.exit("关键词为空")
    stmt = (
        f"SELECT id, content FROM blocks WHERE root_id='{_q(doc_id)}' "
        f"AND content LIKE '%{_q(kw)}%' LIMIT 1"
    )
    data = client().call("sql", {"action": "query", "stmt": stmt})
    rows = data.get("rows") if isinstance(data, dict) else (data or [])
    if not rows:
        return None
    row = rows[0]
    if isinstance(row, dict):
        return {"id": row.get("id", ""), "content": row.get("content", "")}
    return {"id": row[0], "content": row[1] if len(row) > 1 else ""}


# --------------------------------------------------------------------------- 命令


def cmd_resolve(args: argparse.Namespace) -> None:
    d = parse_date(args.date) if args.date else today()
    title = target_title(args.kind, d)
    found = find_doc(title)
    if found:
        print(f"id: {found}")
        print(f"title: {title}")
    else:
        new_id = create_doc(title, "")
        print(f"✅ 已新建文档 {title}（id {new_id}）")
        print(f"id: {new_id}")
        print(f"title: {title}")
    if args.kind == "jingdu":
        print(f"week: {week_label(d)} {week_dates(d)}")
    else:
        print(f"month: {d.year}-{d.month:02d}")


def cmd_has(args: argparse.Namespace) -> None:
    hit = has_keyword(args.doc_id, args.keyword)
    if hit:
        print(f"有: {hit['id']} {hit['content'][:40]}")
    else:
        print("无")


def cmd_append(args: argparse.Namespace) -> None:
    if args.data is not None:
        markdown = args.data
    else:
        markdown = sys.stdin.read()
    block_id = append_markdown(args.doc_id, markdown)
    print(f"✅ 已追加到 {args.doc_id}" + (f"，新块 {block_id}" if block_id else ""))


def cmd_check(_: argparse.Namespace) -> None:
    m = client()
    data = m.call("sql", {"action": "query", "stmt": "SELECT 1 AS ok LIMIT 1"})
    rows = data.get("rows") if isinstance(data, dict) else (data or [])
    print("✅ 环境与端点正常（MCP initialize + sql.query 通过）" if rows else "⚠️ 端点可达但查询无返回")


def main() -> None:
    p = argparse.ArgumentParser(prog="note.py", description="English Learning 精读/生词本 CLI")
    sub = p.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("resolve", help="拿/建周精读或月单词本文档")
    r.add_argument("kind", choices=["jingdu", "vocab"])
    r.add_argument("--date", help="指定日期 YYYY-MM-DD（默认今天）")
    r.set_defaults(func=cmd_resolve)

    h = sub.add_parser("has", help="文档内查重")
    h.add_argument("doc_id")
    h.add_argument("keyword")
    h.set_defaults(func=cmd_has)

    a = sub.add_parser("append", help="追加 markdown（stdin 或 --data）")
    a.add_argument("doc_id")
    a.add_argument("--data", default=None)
    a.set_defaults(func=cmd_append)

    c = sub.add_parser("check", help="环境自检")
    c.set_defaults(func=cmd_check)

    args = p.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
