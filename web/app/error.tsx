"use client";

import { useEffect } from "react";

export default function ErrorPage({ error, reset }: { error: Error & { digest?: string }; reset: () => void }) {
  useEffect(() => {
    console.error(error);
  }, [error]);

  return (
    <section className="empty-state error-state">
      <span className="empty-mark">!</span>
      <h1>数据服务暂时不可用</h1>
      <p>请检查网络与数据服务，然后重新加载。</p>
      <p className="error-detail">{error.message}</p>
      <button className="button" type="button" onClick={reset}>重新加载</button>
    </section>
  );
}
