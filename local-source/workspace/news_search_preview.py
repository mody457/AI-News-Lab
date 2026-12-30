"""Local browser preview for our news-search tools, with correct Arabic RTL.
Place in workspace/ beside news_tools.py.
Usage: python workspace/news_search_preview.py --semantic
"""
from pathlib import Path
from html import escape
import argparse
import webbrowser

from news_tools import NewsTools

DEFAULT_QUERY = "ملاحظات زوار المتحف"
OUTPUT = Path(__file__).resolve().parent / "output" / "search_preview.html"


def text(value):
    return escape(str(value if value is not None else "غير متوفر"), quote=True)


def render_preview(query, employee_id, result):
    cards = []
    for article in result["results"]:
        sources = "".join(
            f'<li dir="ltr">{text(s["record_id"])} — {text(s["source_path"])}</li>'
            for s in article["sources"]
        )
        cards.append(f"""
        <article>
          <div class="meta" dir="ltr">{text(article["date"])} · {text(article["category"])} · {text(article["status"])}</div>
          <h2 dir="auto">{text(article["title"])}</h2>
          <p dir="auto">{text(article["content"])}</p>
          <details><summary>المصادر</summary><ul>{sources}</ul></details>
          <div class="score" dir="ltr">Similarity: {text(article.get("similarity"))}</div>
        </article>""")
    articles = "".join(cards) or '<article>لم تظهر نتائج لهذا الاستعلام.</article>'
    return f"""<!doctype html>
<html lang="ar" dir="rtl"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>News Lab — Search</title>
<style>
*{{box-sizing:border-box}} body{{margin:0;background:#f3f5f7;color:#17202b;font-family:Tahoma,Arial,sans-serif;line-height:1.8}}
main{{max-width:900px;margin:48px auto;padding:0 20px}} h1{{font-size:28px;margin:0}} header,article{{background:white;border:1px solid #e0e4e8;border-radius:12px;padding:22px;margin-bottom:16px}}
h2{{font-size:20px;margin:10px 0}} p{{white-space:pre-wrap;margin:10px 0}} .meta,.score{{color:#53606f;font-size:13px}} .query{{font-size:22px;font-weight:bold;background:#eef2f7;padding:14px;border-radius:8px}} .note{{color:#53606f;font-size:14px}} li{{overflow-wrap:anywhere}} summary{{cursor:pointer;color:#2059b0}} 
</style></head><body><main>
<header><h1>نتائج البحث في الأرشيف</h1>
<div class="meta" dir="ltr">Employee {text(employee_id)} · {text(result["method"])}</div>
<div class="query" dir="auto">{text(query)}</div>
<p class="note">درجة التشابه تساعد على ترتيب النتائج؛ لا تثبت أن الخبر يجيب عن السؤال. البيانات اصطناعية.</p>
</header>
{articles}
</main></body></html>"""


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--query", default=DEFAULT_QUERY)
    parser.add_argument("--semantic", action="store_true")
    parser.add_argument("--employee", type=int, default=24)
    parser.add_argument("--no-open", action="store_true")
    args = parser.parse_args()
    tools = NewsTools(args.employee, semantic=args.semantic)
    try:
        result = tools.search_news(args.query, limit=5)
    finally:
        tools.close()
    OUTPUT.parent.mkdir(exist_ok=True)
    OUTPUT.write_text(render_preview(args.query, args.employee, result), encoding="utf-8")
    print("Browser preview saved to workspace/output/search_preview.html")
    if not args.no_open:
        webbrowser.open(OUTPUT.as_uri())


if __name__ == "__main__":
    main()
