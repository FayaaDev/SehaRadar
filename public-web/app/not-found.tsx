import type { Metadata } from "next"

export const metadata: Metadata = { title: "الصفحة غير موجودة", robots: { index: false, follow: true } }

export default function NotFound() {
  return <main className="site-main"><section className="single gh-canvas reader-state">
    <h1>الصفحة غير موجودة</h1>
    <p>لم نعثر على الصفحة المطلوبة. ربما تغيّر رابطها أو لم تعد منشورة.</p>
    <p><a href="/news/">العودة إلى الأخبار</a></p>
  </section></main>
}
