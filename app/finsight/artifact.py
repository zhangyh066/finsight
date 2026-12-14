import html
from urllib.parse import urlsplit


PERSPECTIVES = {
    "positive": "积极来源表述",
    "pressure": "需要留意的来源表述",
    "background": "中性背景",
}


def escape(value) -> str:
    return html.escape(str(value), quote=True)


def safe_url(value) -> str | None:
    if not value:
        return None
    parsed = urlsplit(str(value))
    if parsed.scheme not in {"http", "https"} or parsed.username or parsed.password:
        return None
    return str(value)


def source_link(evidence) -> str:
    url = safe_url(evidence.url)
    if not url:
        return ""
    return f'<a href="{escape(url)}" rel="noreferrer">核对原文</a>'


def claim_section(key, board) -> str:
    claims = [
        claim for claim in board.claims
        if board.perspectives.get(claim.claim_id) == key
    ]
    evidence_by_id = {item.evidence_id: item for item in board.evidence}
    cards = []
    for claim in claims:
        article = next((
            evidence_by_id[evidence_id]
            for evidence_id in claim.evidence_ids
            if evidence_id in evidence_by_id and evidence_by_id[evidence_id].kind == "news_article"
        ), None)
        source = ""
        if article:
            metadata = article.value if isinstance(article.value, dict) else {}
            document = (
                f'<span class="chip">巨潮 {escape(metadata["document_id"])} · '
                f'{escape(metadata.get("document_type", "公告"))}</span>'
                if metadata.get("document_id") else ""
            )
            source = (
                f'<div class="source">{escape(article.source)} · '
                f'{escape(article.published_at or "发布时间未知")} · '
                f'{document} {source_link(article)}</div>'
            )
        cards.append(
            f'<article class="claim"><strong>{escape(claim.value or claim.predicate)}</strong>{source}</article>'
        )
    if not cards:
        cards.append('<p class="muted">当前没有此类材料，系统没有为平衡观点补造内容。</p>')
    return f'<section><h2>{escape(PERSPECTIVES[key])}</h2>{"".join(cards)}</section>'


def comparison_section(run) -> str:
    comparison = run.comparison
    if comparison is None:
        return ""
    added = "".join(
        f'<li>{escape(item.title)} · {source_link(item)}</li>'
        for item in comparison.added_materials
    )
    removed = "".join(
        f'<li>{escape(item.title)} · {source_link(item)}</li>'
        for item in comparison.removed_materials
    )
    return (
        f'<section><h2>两期证据差异</h2><p>新增 {len(comparison.added_materials)} 份 · '
        f'退出 {len(comparison.removed_materials)} 份 · 版本变化 {len(comparison.changed_materials)} 份 · '
        f'保持不变 {comparison.unchanged_material_count} 份。差异不直接等于企业事实反转。</p>'
        f'<div class="grid"><div><h3>新增材料</h3><ul>{added or "<li>无</li>"}</ul></div>'
        f'<div><h3>退出材料</h3><ul>{removed or "<li>无</li>"}</ul></div></div></section>'
    )


def build_artifact_html(run) -> str:
    if run.policy_result is not None:
        return build_policy_artifact_html(run)
    board = run.board
    if board is None:
        raise ValueError("研究任务尚未生成简报，不能创建 Artifact")
    unknowns = "".join(
        f'<li><strong>{escape(claim.predicate)}</strong><ul>'
        + "".join(f"<li>{escape(item)}</li>" for item in claim.limitations)
        + "</ul></li>"
        for claim in board.unknowns
    ) or "<li>当前没有额外未知事项。</li>"
    steps = "".join(
        f'<li><strong>{escape(step.name)}</strong> · {escape(step.status)}<br>'
        f'<span class="muted">{escape(step.summary)}</span></li>'
        for step in run.steps
    )
    limitations = "".join(
        f"<li>{escape(item)}</li>"
        for item in [*run.limitations, *board.limitations]
    )
    company = board.company
    title = f"{company.display_name} · 证据研究简报"
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{escape(title)}</title>
<style>
:root{{--ink:#123b32;--muted:#52675f;--line:#d7dfd9;--paper:#f5f7f3;--surface:#fff}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--paper);color:var(--ink);font:15px/1.75 system-ui,-apple-system,"Segoe UI","Microsoft YaHei",sans-serif}}
main{{max-width:960px;margin:auto;padding:36px 22px}}header{{padding:28px 30px;background:var(--ink);color:#f5f7f3}}
h1{{margin:10px 0;font-size:32px}}h2{{margin-top:30px;border-bottom:2px solid var(--line);padding-bottom:8px;font-size:21px}}
.meta,.source,.muted{{color:var(--muted)}}header .meta{{color:#c6d9cd}}.claim{{margin:14px 0;padding:16px;border:1px solid var(--line);background:var(--surface)}}
.source{{display:flex;flex-wrap:wrap;gap:8px;margin-top:10px;font-size:12px}}a{{color:#245fa8}}.chip{{padding:2px 6px;border:1px solid var(--line)}}
.grid{{display:grid;grid-template-columns:repeat(3,1fr);gap:12px}}.metric{{padding:14px;background:var(--surface);border:1px solid var(--line)}}
.metric strong{{display:block;font-size:24px}}code{{overflow-wrap:anywhere}}li{{margin:8px 0}}@media(max-width:640px){{.grid{{grid-template-columns:1fr}}main{{padding:18px 12px}}header{{padding:22px 18px}}}}
</style>
</head>
<body><main>
<header><div class="meta">FINSIGHT · 可核验研究 Artifact</div><h1>{escape(title)}</h1>
<p>{escape(board.question)}</p><p class="meta">企业代码 {escape(company.stock_code)} · 快照 {escape(board.created_at)} · 研究状态 {escape(board.status)}</p></header>
<section class="grid">
<div class="metric"><strong>{board.coverage.get("direct_material_count", 0)}</strong>份入选材料</div>
<div class="metric"><strong>{len(board.claims)}</strong>条来源陈述</div>
<div class="metric"><strong>{len(board.unknowns)}</strong>项信息缺口</div>
</section>
{comparison_section(run)}
<section><h2>阅读边界</h2><p>本文件整理来源表述与模型分析，不构成企业评级、事实独立证明、因果判断或投资建议。原始证据不可被本文覆盖。</p></section>
{claim_section("positive", board)}
{claim_section("pressure", board)}
{claim_section("background", board)}
<section><h2>目前不能判断什么</h2><ul>{unknowns}</ul></section>
<section><h2>任务执行记录</h2><ol>{steps}</ol></section>
<section><h2>解释边界</h2><ul>{limitations}</ul></section>
<footer><p class="muted">研究任务 <code>{escape(run.run_id)}</code><br>研究快照 <code>{escape(board.board_id)}</code><br>输入清单 <code>{escape(board.input_manifest_hash)}</code></p>
<p class="muted">此 HTML 无脚本、无外部样式或生成 API 调用。链接是否可访问取决于原始来源与网络环境。</p></footer>
</main></body></html>"""


def build_policy_artifact_html(run) -> str:
    result = run.policy_result
    evidence = "".join(
        f'<article class="claim"><strong>{escape(item.title)}</strong>'
        f'<div class="source">{escape(item.source)} · {escape(item.published_at or "时间未知")} · {source_link(item)}</div></article>'
        for item in result.evidence
    ) or '<p class="muted">当前没有命中的官方政策材料，未使用媒体或模型生成补位。</p>'
    unknowns = "".join(
        f'<li><strong>{escape(claim.predicate)}</strong><ul>'
        + "".join(f"<li>{escape(item)}</li>" for item in claim.limitations)
        + "</ul></li>"
        for claim in result.unknowns
    )
    limitations = "".join(f"<li>{escape(item)}</li>" for item in [*run.limitations, *result.limitations])
    steps = "".join(
        f'<li><strong>{escape(step.name)}</strong> · {escape(step.status)}<br>'
        f'<span class="muted">{escape(step.summary)}</span></li>'
        for step in run.steps
    )
    return f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>政策追踪 · {escape(result.topic)}</title>
<style>body{{max-width:960px;margin:auto;padding:28px 20px;background:#f5f7f3;color:#123b32;font:15px/1.75 system-ui,-apple-system,"Segoe UI","Microsoft YaHei",sans-serif}}header{{padding:24px;background:#123b32;color:#f5f7f3}}h1{{margin:8px 0}}h2{{margin-top:28px;border-bottom:2px solid #d7dfd9;padding-bottom:8px}}.claim{{margin:14px 0;padding:16px;border:1px solid #d7dfd9;background:#fff}}.source,.muted{{color:#52675f}}a{{color:#245fa8}}li{{margin:8px 0}}code{{overflow-wrap:anywhere}}</style></head>
<body><header><div>FinSight · 政策材料追踪</div><h1>{escape(result.topic)}</h1><p>命中 {len(result.evidence)} 份官方材料 · {len(result.unknowns)} 项信息缺口</p></header><main>
<section><h2>阅读边界</h2><p>本文件只整理官方来源的字面命中，不生成政策影响、实施效果、市场预测或投资建议。</p></section>
<section><h2>官方材料</h2>{evidence}</section>
<section><h2>目前不能判断什么</h2><ul>{unknowns}</ul></section>
<section><h2>任务执行记录</h2><ol>{steps}</ol></section>
<section><h2>解释边界</h2><ul>{limitations}</ul></section>
<footer><p class="muted">研究任务 <code>{escape(run.run_id)}</code><br>输入清单 <code>{escape(result.manifest_hash)}</code></p><p class="muted">无脚本、无外部样式或生成 API 调用。</p></footer>
</main></body></html>"""
