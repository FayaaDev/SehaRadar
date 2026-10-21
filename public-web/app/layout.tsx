import type { Metadata } from "next"
import type { ReactNode } from "react"
import "./reader.css"

export const dynamic = "force-dynamic"
export const revalidate = 0
export const metadata: Metadata = {
  metadataBase: new URL("https://seharadar.com"),
  title: { default: "رادار صحة", template: "%s — رادار صحة" },
  description: "رصد يومي لأخبار الصحة العامة",
  icons: { icon: "/reader/brand/seharadar-favicon-32.png", apple: "/reader/brand/seharadar-apple-touch-icon.png" },
}

export default function RootLayout({ children }: { children: ReactNode }) {
  return <html lang="ar" dir="rtl">
    <head>
      <link rel="stylesheet" href="/reader/edition.css" />
      <link rel="stylesheet" href="/reader/newsroom-rtl.css" />
      <link rel="stylesheet" href="/reader/brand/branding.css" />
    </head>
    <body className="is-head-left-logo reader">
      <a className="newsroom-skip" href="#newsroom-content">انتقل إلى المحتوى</a>
      <div className="site">
        <header id="gh-head" className="gh-head gh-outer">
          <div className="gh-head-inner">
            <div className="gh-head-brand"><div className="gh-head-brand-wrapper">
              <a className="gh-head-logo" href="/news/" aria-label="رادار صحة — الأخبار">
                <span className="smoke-branding-wordmark"><img src="/reader/brand/seharadar-icon.png" alt="" width="40" height="40" /><span>رادار صحة</span></span>
              </a>
            </div></div>
            <nav className="gh-head-menu" aria-label="التنقل الرئيسي">
              <ul className="nav">
                <li><a href="/news/">اخبار</a></li>
                <li><a href="/weekly-newsletter/">النشرة الوبائية الاسبوعية</a></li>
                <li><a href="/tag/weekly-newsletter/">النشرات السابقة</a></li>
              </ul>
            </nav>
          </div>
        </header>
        <div className="site-content" id="newsroom-content" tabIndex={-1}>{children}</div>
        <footer className="gh-foot gh-outer">
          <div className="gh-foot-inner gh-inner">
            <div className="smoke-branding-footer">
              <a className="smoke-branding-footer-logo" href="/news/">
                <img className="smoke-branding-lockup" src="/reader/brand/seharadar-logo-horizontal-dark.png" alt="رادار صحة" width="240" />
                <span className="smoke-branding-wordmark smoke-branding-compact"><img src="/reader/brand/seharadar-icon.png" alt="" width="40" height="40" /><span>رادار صحة</span></span>
              </a>
              <div className="gh-copyright">© {new Date().getFullYear()}</div>
              <div className="smoke-branding-social">
                <a href="https://x.com/SehaRadar" target="_blank" rel="noopener noreferrer" aria-label="رادار صحة على X"><svg className="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M18.24 2.25h3.31l-7.23 8.26 8.51 11.24h-6.66l-5.21-6.82-5.97 6.82H1.68l7.73-8.84L1.25 2.25h6.83l4.79 6.23zm-1.16 17.52h1.84L7.08 4.13H5.12z" /></svg></a>
                <a href="https://www.instagram.com/SehaRadar/" target="_blank" rel="noopener noreferrer" aria-label="رادار صحة على إنستغرام"><svg className="icon" viewBox="0 0 24 24" aria-hidden="true"><g fill="none" stroke="currentColor" strokeWidth="2"><rect x="3" y="3" width="18" height="18" rx="5" /><circle cx="12" cy="12" r="4" /></g><circle cx="17.5" cy="6.5" r="1" /></svg></a>
              </div>
            </div>
            <nav className="gh-foot-menu" aria-label="روابط التذييل"><ul className="nav">
              <li><a href="/news/">اخبار</a></li>
              <li><a href="/weekly-newsletter/">النشرة الوبائية الاسبوعية</a></li>
              <li><a href="/tag/weekly-newsletter/">النشرات السابقة</a></li>
            </ul></nav>
          </div>
        </footer>
      </div>
    </body>
  </html>
}
