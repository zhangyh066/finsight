import Link from "next/link";

export default function NotFound() {
  return (
    <section className="empty-state">
      <span className="empty-mark">404</span>
      <h1>页面或记录不存在</h1>
      <p>请从真实新闻、事件或主题列表重新选择。</p>
      <Link href="/" className="button">返回首页</Link>
    </section>
  );
}
