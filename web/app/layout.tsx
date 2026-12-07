import type { Metadata, Viewport } from "next";
import { AppShell } from "../components/AppShell";
import "./globals.css";

export const metadata: Metadata = {
  title: {
    default: "FinSight · 证据研究台",
    template: "%s · FinSight",
  },
  description: "以真实新闻、事件和可追溯证据帮助用户理解财经信息。",
};

export const viewport: Viewport = {
  themeColor: "#173b34",
  colorScheme: "light",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="zh-CN">
      <body>
        <AppShell>{children}</AppShell>
      </body>
    </html>
  );
}
