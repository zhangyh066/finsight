from app.finsight.models import SourceConfig


SOURCES = (
    SourceConfig(
        source_id="stats_gov_cn",
        feed_id="stats_zxfb",
        name="国家统计局·数据发布",
        publisher="国家统计局",
        source_type="official_statistics",
        feed_url="https://www.stats.gov.cn/sj/zxfb/rss.xml",
        allowed_item_hosts=frozenset({"www.stats.gov.cn"}),
        provenance_notes="国家统计局 RSS 订阅页明确提供该栏目；只保存 feed 必要内容，不推断全文转载权。",
    ),
    SourceConfig(
        source_id="stats_gov_cn",
        feed_id="stats_sjjd",
        name="国家统计局·数据解读",
        publisher="国家统计局",
        source_type="official_statistics",
        feed_url="https://www.stats.gov.cn/sj/sjjd/rss.xml",
        allowed_item_hosts=frozenset({"www.stats.gov.cn"}),
        provenance_notes="国家统计局 RSS 订阅页明确提供该栏目；只保存 feed 必要内容，不推断全文转载权。",
    ),
    SourceConfig(
        source_id="chinanews",
        feed_id="chinanews_finance",
        name="中国新闻网·财经新闻",
        publisher="中国新闻网",
        source_type="financial_media",
        feed_url="https://www.chinanews.com/rss/finance.xml",
        allowed_item_hosts=frozenset({"www.chinanews.com", "www.chinanews.com.cn"}),
        provenance_notes="中国新闻网 robots 允许公开路径，原生 RSS 返回实时条目；仅保存 feed 摘要，不抓取正文。",
    ),
)

SOURCE_BY_FEED = {source.feed_id: source for source in SOURCES}


def get_source(feed_id: str) -> SourceConfig | None:
    return SOURCE_BY_FEED.get(feed_id)


def known_feed_id(feed_id: str) -> bool:
    if get_source(feed_id) is not None:
        return True
    from app.finsight.akshare_feeds import FEED_BY_ID
    from app.finsight.cninfo_disclosure import CNINFO_SOURCE
    from app.finsight.stock_news import STOCK_NEWS_SOURCE
    return feed_id in FEED_BY_ID or feed_id in {STOCK_NEWS_SOURCE.feed_id, CNINFO_SOURCE.feed_id}
