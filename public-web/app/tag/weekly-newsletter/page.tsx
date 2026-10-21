import type { Metadata } from "next"
import { notFound } from "next/navigation"
import { getWeekly } from "../../../lib/ghost"

export const dynamic = "force-dynamic"
export const revalidate = 0
type Props = { params: Promise<{ page?: string }> }

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const { page } = await params
  const path = !page || page === "1" ? "/tag/weekly-newsletter/" : `/tag/weekly-newsletter/page/${page}/`
  const title = !page || page === "1" ? "النشرات الوبائية السابقة" : `النشرات الوبائية السابقة — صفحة ${page}`
  return { title, description: "جميع النشرات حسب الأسبوع الوبائي", alternates: { canonical: path },
    openGraph: { title, description: "جميع النشرات حسب الأسبوع الوبائي", url: path, siteName: "رادار صحة", locale: "ar_SA", type: "website" },
    twitter: { card: "summary", title, description: "جميع النشرات حسب الأسبوع الوبائي" } }
}

export default async function WeeklyArchive({ params }: Props) {
  const { page: value } = await params
  if (value !== undefined && !/^[1-9]\d{0,3}$/.test(value)) notFound()
  const page = value === undefined ? 1 : Number(value)
  if (page > 1000) notFound()
  const { posts, pagination } = await getWeekly(page)
  if (!posts.length) notFound()
  return <main className="site-main"><article className="single">
    <header className="single-header gh-canvas"><h1 className="single-title">النشرات الوبائية السابقة</h1></header>
    <div className="single-content gh-content gh-canvas">
      <p><a href="/weekly-newsletter/">قراءة أحدث نشرة</a></p>
      <ul className="newsletter-archive-links">{posts.map(post => <li key={post.id}><a dir="auto" href={`/${encodeURIComponent(post.slug)}/`}>{post.title}</a></li>)}</ul>
      <nav className="load-more newsroom-pagination" aria-label="صفحات النشرات">
        {pagination.prev && <a className="button button-secondary" rel="prev" href={pagination.prev === 1 ? "/tag/weekly-newsletter/" : `/tag/weekly-newsletter/page/${pagination.prev}/`} aria-label="الأحدث">→</a>}
        <span>صفحة {pagination.page} من {pagination.pages}</span>
        {pagination.next && <a className="button button-secondary" rel="next" href={`/tag/weekly-newsletter/page/${pagination.next}/`} aria-label="الأقدم">←</a>}
      </nav>
    </div>
  </article></main>
}
