"""已读进度与跳转的纯函数（static/readscope.js）：缺失/不可读段不计入分母与“未读”（用 node 执行，缺 node 时跳过）。"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

JS = Path(__file__).resolve().parents[1] / "static" / "readscope.js"
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="需要 node")


def run(expr: str):
    code = f"const R=require({json.dumps(str(JS))});const rows=[" \
           "{type:'heading',cells:{zh:{},en:{}}}," \
           "{type:'block',cells:{zh:{},en:{}},id:'a'}," \
           "{type:'block',cells:{zh:{}},id:'b'}," \
           "{type:'block',cells:{en:{}},id:'c'}," \
           "{type:'block',cells:{zh:{},en:{}},deleted:true,id:'d'}," \
           "{type:'block',cells:{zh:{},en:{}},id:'e'}];" \
           "const read=new Set(['a']);const isRead=r=>read.has(r.id);" \
           f"console.log(JSON.stringify({expr}));"
    return json.loads(subprocess.run(["node", "-e", code], check=True, capture_output=True, text=True).stdout)


def test_denominator_per_view():
    assert run("R.progress(rows,'dual',isRead)") == {"read": 1, "total": 4}  # a b c e；标题与已删除不计
    assert run("R.progress(rows,'zh',isRead)") == {"read": 1, "total": 3}  # a b e：c 缺中文
    assert run("R.progress(rows,'en',isRead)") == {"read": 1, "total": 3}  # a c e：b 缺英文


def test_next_unread_skips_missing_and_wraps():
    assert run("R.nextUnread(rows,'en',isRead,1,1)") == 3  # 英文视图跳过缺英文的 b
    assert run("R.nextUnread(rows,'zh',isRead,1,1)") == 2
    assert run("R.nextUnread(rows,'dual',isRead,5,1)") == 2  # 到末尾循环回头
    assert run("R.nextUnread(rows,'dual',isRead,2,-1)") == 5  # 向前越过开头循环
    assert run("R.nextUnread(rows,'dual',isRead,-1,1)") == 2
    assert run("R.nextUnread(rows,'dual',isRead,-1,1,(r,i)=>i===2)") == 3  # 被筛选隐藏的跳过


def test_all_read_returns_minus_one():
    assert run("R.nextUnread(rows,'zh',r=>true,0,1)") == -1
    assert run("R.progress(rows,'zh',r=>true)") == {"read": 3, "total": 3}


def test_stale_count_and_next():
    """“读后有改动”：只数当前视图可阅读的段；跳转同样跳过不可读与隐藏的段。"""
    st = "(r=>['b','c','d'].includes(r.id))"
    assert run(f"R.count(rows,'dual',{st})") == 2  # b c；已删除的 d 不计
    assert run(f"R.count(rows,'zh',{st})") == 1  # c 缺中文
    assert run(f"R.nextWhere(rows,'dual',{st},-1,1)") == 2
    assert run(f"R.nextWhere(rows,'dual',{st},2,1)") == 3
    assert run(f"R.nextWhere(rows,'dual',{st},3,1)") == 2  # 循环
    assert run(f"R.nextWhere(rows,'en',{st},-1,1,(r,i)=>i===3)") == -1
