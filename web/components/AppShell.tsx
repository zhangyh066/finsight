"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";

const navigation = [
  {
    label: "总览",
    links: [{ href: "/", label: "研究首页" }],
  },
  {
    label: "阅读",
    links: [
      { href: "/news", label: "财经新闻" },
      { href: "/companies", label: "企业监控" },
      { href: "/topics", label: "热点主题" },
      { href: "/briefings", label: "今日简报" },
    ],
  },
  {
    label: "研究",
    links: [
      { href: "/research", label: "证据研究" },
      { href: "/events", label: "财经事件" },
      { href: "/agent", label: "AI 研究助手" },
      { href: "/evaluation", label: "人工评估" },
    ],
  },
];

function BrandMark() {
  return (
    <svg className="brand-mark" viewBox="0 0 36 36" fill="none" aria-hidden="true">
      <path d="M9 18h9m0 0 9-9m-9 9 9 9" stroke="currentColor" strokeWidth="1.8" />
      <circle cx="8" cy="18" r="3.5" fill="currentColor" />
      <circle cx="19" cy="18" r="3.5" fill="currentColor" />
      <circle cx="29" cy="8" r="3.5" fill="currentColor" />
      <circle cx="29" cy="28" r="3.5" fill="currentColor" />
    </svg>
  );
}

export function AppShell({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const links = navigation.flatMap((group) => group.links);
  const current = links.find(({ href }) => pathname === href || (href !== "/" && pathname.startsWith(`${href}/`)));

  return (
    <div className="app-shell">
      <aside className="app-sidebar">
        <Link href="/" className="brand" aria-label="FinSight 研究首页">
          <BrandMark />
          <span className="brand-copy">
            <strong>FinSight</strong>
            <small>证据研究台</small>
          </span>
        </Link>
        <nav className="main-nav" aria-label="主导航">
          {navigation.map((group) => (
            <div className="nav-group" key={group.label}>
              <span className="nav-group-label">{group.label}</span>
              {group.links.map(({ href, label }) => {
                const active = pathname === href || (href !== "/" && pathname.startsWith(`${href}/`));
                return (
                  <Link key={href} href={href} className={`nav-link${active ? " active" : ""}`} aria-current={active ? "page" : undefined}>
                    {label}
                  </Link>
                );
              })}
            </div>
          ))}
        </nav>
        <div className="sidebar-note">
          <strong>证据边界</strong>
          <p>原文、模型分析与人工复核分开保存。缺少材料时明确显示，不生成补齐。</p>
        </div>
      </aside>
      <div className="app-main">
        <div className="workspace-topline">
          <span>{current?.label ?? "记录详情"}</span>
          <span>本地研究空间</span>
        </div>
        <main className="workspace-content">{children}</main>
        <footer className="site-footer">
          <span>事实先于观点，缺失必须明示。</span>
          <a href="https://github.com/zhangyh066/finsight" target="_blank" rel="noreferrer">项目源代码</a>
        </footer>
      </div>
    </div>
  );
}
