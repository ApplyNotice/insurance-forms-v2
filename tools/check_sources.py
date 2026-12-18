#!/usr/bin/env python3
"""印出各公司的更新狀態，並在 CI 裡用 ::warning:: 標出來。

用法：
    python tools/check_sources.py
    python tools/check_sources.py --strict   # 有任何一家失敗就 exit 1

為什麼要有這支：
    單一公司抓取失敗時，scrape.py 仍然會寫檔（sources[].ok=false）並 exit 0，
    這是刻意設計的——不能因為一家官網改版就整天不更新其他家。
    但在 GitHub Actions 裡，exit 0 等於綠色打勾，沒人會發現。
    這支把失敗的公司轉成 workflow annotation，讓 Actions 頁面出現黃色警示。

「本次未執行」是 S0 留下的示範資料，不算失敗。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT = ROOT / "docs" / "forms.json"

NOT_RUN = "本次未執行"


def main(argv=None) -> int:
    argv = argv if argv is not None else sys.argv
    args = [a for a in argv[1:] if not a.startswith("-")]
    strict = "--strict" in argv[1:]
    path = Path(args[0]) if args else DEFAULT

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        print(f"::error::讀不到 {path}：{e}")
        return 1

    sources = data.get("sources") or []
    failed, pending, ok = [], [], []

    for s in sources:
        name = s.get("name") or s.get("company")
        if s.get("ok"):
            ok.append(f"{name} {s.get('count', '?')}")
        elif str(s.get("error") or "").startswith(NOT_RUN):
            pending.append(name)
        else:
            failed.append((name, s.get("error") or "未說明原因"))

    print(f"成功 {len(ok)} 家：" + ("、".join(ok) if ok else "（無）"))
    if pending:
        print(f"尚未接入 {len(pending)} 家：" + "、".join(pending))
    if failed:
        print(f"失敗 {len(failed)} 家：")
        for name, err in failed:
            print(f"  - {name}：{err}")
            # CI 專用語法；本機跑只會印出這一行字
            print(f"::warning title={name} 更新失敗::{err}")

    if not failed:
        print("結果：所有已接入的公司都更新成功")

    return 1 if (strict and failed) else 0


if __name__ == "__main__":
    sys.exit(main())
