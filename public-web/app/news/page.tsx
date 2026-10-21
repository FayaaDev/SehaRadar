import type { Metadata } from "next"
import { notFound } from "next/navigation"
import { getNews } from "../../lib/ghost"

export const dynamic = "force-dynamic"
export const revalidate = 0
type Props = { params: Promise<{ page?: string }> }

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const { page } = await params
  const path = !page || page === "1" ? "/news/" : `/news/page/${page}/`
  const title = !page || page === "1" ? "اخبار" : `اخبار — صفحة ${page}`
  return { title, description: "رصد يومي لأخبار الصحة العامة", alternates: { canonical: path },
    openGraph: { title, description: "رصد يومي لأخبار الصحة العامة", url: path, siteName: "رادار صحة", locale: "ar_SA", type: "website" },
    twitter: { card: "summary", title, description: "رصد يومي لأخبار الصحة العامة" } }
}

export default async function News({ params }: Props) {
  const { page: value } = await params
  if (value !== undefined && !/^[1-9]\d{0,3}$/.test(value)) notFound()
  const page = value === undefined ? 1 : Number(value)
  if (page > 1000) notFound()
  const { posts, pagination } = await getNews(page)
  if (page > 1 && !posts.length) notFound()
  return <main className="site-main">
    <h1 className="reader-visually-hidden">اخبار</h1>
    <div className="gh-canvas">
      <div className="post-feed news-feed">
        {posts.map(post => <article className="feed" key={post.id}>
          {post.feature_image && <img className="news-thumbnail" src={post.feature_image} sizes="(max-width: 575px) 96px, 160px" width="160" height="120" alt={post.feature_image_alt || ""} loading="lazy" decoding="async" />}
          <div className="feed-wrapper">
            <h2 className="feed-title" dir="auto">{post.title}</h2>
            <div className="feed-right">
              <time className="feed-date" dateTime={post.published_at}>{new Date(post.published_at).toLocaleDateString("ar-SA-u-ca-gregory-nu-latn", { day: "2-digit", month: "short", year: "numeric", timeZone: "Asia/Riyadh" })}</time>
            </div>
            <p className="news-excerpt" dir="auto">{post.plaintext.slice(0, 200)}...</p>
          </div>
          <a className="u-permalink" href={`/${encodeURIComponent(post.slug)}/`} aria-label={post.title} />
        </article>)}
        {!posts.length && <p className="newsroom-empty">لم تُنشر أخبار بعد. ستظهر الأخبار هنا بعد نشرها.</p>}
      </div>
      {pagination.pages > 0 && <nav className="load-more newsroom-pagination" aria-label="صفحات الأخبار">
        {pagination.prev && <a className="button button-secondary" rel="prev" href={pagination.prev === 1 ? "/news/" : `/news/page/${pagination.prev}/`} aria-label="الأحدث">→</a>}
        <span>صفحة {pagination.page} من {pagination.pages}</span>
        {pagination.next && <a className="button button-secondary" rel="next" href={`/news/page/${pagination.next}/`} aria-label="الأقدم">←</a>}
      </nav>}
    </div>
  </main>
}
