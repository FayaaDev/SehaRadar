import type { Metadata } from "next"
import { notFound } from "next/navigation"
import { getNewsArticle, getWeeklyPrintDownload, newsPostMetadata } from "../../lib/ghost"
import { splitExpertStatement } from "../../lib/expert-statement"
import { placeWeeklyPrintLink } from "../../lib/weekly-print"

export const dynamic = "force-dynamic"
export const revalidate = 0
type Props = { params: Promise<{ slug: string }> }

async function articleForRoute(params: Props["params"]) {
  // vinext params stay URI-encoded; decode once before Ghost encodes its API path.
  let slug = (await params).slug
  try { slug = decodeURIComponent(slug) } catch { return null }
  return getNewsArticle(slug)
}

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const post = await articleForRoute(params)
  if (!post) notFound()
  return newsPostMetadata(post)
}

export default async function Article({ params }: Props) {
  const post = await articleForRoute(params)
  if (!post) notFound()
  const download = await getWeeklyPrintDownload(post)
  const { statement, body } = post.tags.some(tag => tag.slug === "weekly-newsletter")
    ? { statement: "", body: post.html } : splitExpertStatement(post.html)
  const content = placeWeeklyPrintLink(body, download)
  return <main className="site-main"><article className="single">
    <header className="single-header gh-canvas">
      <div className="single-meta"><span className="single-meta-item single-meta-date"><time dateTime={post.published_at}>{new Date(post.published_at).toLocaleDateString("ar-SA-u-ca-gregory-nu-latn", { day: "2-digit", month: "short", year: "numeric", timeZone: "Asia/Riyadh" })}</time></span></div>
      <h1 className="single-title" dir="auto">{post.title}</h1>
      {statement && <div className="expert-statement-slot" dangerouslySetInnerHTML={{ __html: statement }} />}
      {post.feature_image && <figure className="single-media kg-width-wide"><img src={post.feature_image} alt={post.feature_image_alt || post.title} fetchPriority="high" />
        {post.feature_image_caption && <figcaption dir="auto" dangerouslySetInnerHTML={{ __html: post.feature_image_caption }} />}
      </figure>}
    </header>
    <div className="single-content gh-content gh-canvas" dir="auto" dangerouslySetInnerHTML={{ __html: content.html }} />
    {download && !content.placed && <div className="gh-content gh-canvas" dir="rtl"><p><a href={download}>تحميل النسخة المطبوعة</a></p></div>}
  </article></main>
}
