import type { Metadata } from "next";
import Link from "next/link";
import "./globals.css";

export const metadata: Metadata = {
  title: {
    default: "FinSight · 财经信息智能分析",
    template: "%s · FinSight",
  },
  description: "以真实新闻、事件和可追溯证据帮助用户理解财经信息。",
};

const navigation = [
  ["/", "首页"],
  ["/news", "财经新闻"],
  ["/events", "财经事件"],
  ["/topics", "热点主题"],
  ["/briefings", "今日简报"],
  ["/evaluation", "人工评估"],
  ["/agent", "AI 财经助手"],
];

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="zh-CN">
      <body>
        <header className="site-header">
          <div className="header-inner">
            <Link href="/" className="brand" aria-label="FinSight 首页">
              <span className="brand-mark">F</span>
              <span>
                <strong>FinSight</strong>
                <small>财经信息智能分析</small>
              </span>
            </Link>
            <nav className="main-nav" aria-label="主导航">
              {navigation.map(([href, label]) => (
                <Link key={href} href={href}>{label}</Link>
              ))}
            </nav>
          </div>
        </header>
        <main className="container">{children}</main>
        <footer className="site-footer">
          <span>事实优先 · 来源透明 · 证据可追溯</span>
          <span>新闻情绪不等于投资价值，语义相似不等于事实相同。</span>
        </footer>
      </body>
    </html>
  );
}
