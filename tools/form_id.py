#!/usr/bin/env python3
"""算出 forms.json 要用的表格 id：sha1(url)[:12]。

用法：
    python tools/form_id.py https://www.aia.com.hk/xxx.pdf
    python tools/form_id.py https://a.pdf https://b.pdf

用途：手動維護 services.json 的映射、或核對爬蟲產出的 id 是否正確。
"""
import hashlib
import sys


def form_id(url: str) -> str:
    return hashlib.sha1(url.strip().encode("utf-8")).hexdigest()[:12]


def main(argv):
    urls = [u for u in argv[1:] if u.strip()]
    if not urls:
        print(__doc__.strip())
        return 2
    for url in urls:
        print(f"{form_id(url)}  {url}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))