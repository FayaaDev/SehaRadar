import type { Metadata } from "next"
import { getLatestWeekly, getWeeklyPrintDownload, newsPostMetadata } from "../../lib/ghost"
import { placeWeeklyPrintLink } from "../../lib/weekly-print"

export const dynamic = "force-dynamic"
export const revalidate = 0

export async function generateMetadata(): Promise<Metadata> {
  const post = await getLatestWeekly()
  if (post) return newsPostMetadata(post)
  const title = "النشرة الوبائية الاسبوعية"
  const description = "النشرة الوبائية الاسبوعية — رادار صحة"
  const canonical = "/weekly-newsletter/"
  return { title, description, alternates: { canonical },
    openGraph: { title, description, url: canonical, siteName: "رادار صحة", locale: "ar_SA", type: "website", images: [] },
    twitter: { card: "summary", title, description, images: [] } }
}

export default async function LatestWeekly() {
  const post = await getLatestWeekly()
  const download = post ? await getWeeklyPrintDownload(post) : null
  const content = placeWeeklyPrintLink(post?.html || "", download)
  return <main className="site-main">
    {post ? <article className="single">
      <header className="single-header gh-canvas"><h1 className="single-title" dir="auto">{post.title}</h1>
        {post.feature_image && <figure className="single-media kg-width-wide"><img src={post.feature_image} alt={post.feature_image_alt || post.title} fetchPriority="high" />
          {post.feature_image_caption && <figcaption dir="auto" dangerouslySetInnerHTML={{ __html: post.feature_image_caption }} />}
        </figure>}
      </header>
      <div className="single-content gh-content gh-canvas" dir="auto" dangerouslySetInnerHTML={{ __html: content.html }} />
      {download && !content.placed && <div className="gh-content gh-canvas" dir="rtl"><p><a href={download}>تحميل النسخة المطبوعة</a></p></div>}
    </article> : <div className="single-content gh-content gh-canvas">
      <h1>النشرة الوبائية الاسبوعية</h1>
      <p>لم تُنشر نشرة بعد. ستظهر أحدث نشرة هنا بعد نشرها.</p>
    </div>}
    <nav className="gh-content gh-canvas" aria-label="أرشيف النشرات"><p><a href="/tag/weekly-newsletter/">جميع النشرات حسب الأسبوع الوبائي</a></p></nav>
  </main>
}
