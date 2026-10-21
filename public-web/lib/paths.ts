// Classification only: keep the original request URL for rendering and proxying.
export function readerPath(requestURLpathname: string): { path: string; isRsc: boolean } | null {
  let path: string
  try { path = decodeURIComponent(requestURLpathname) } catch { return null }
  const isRsc = path.endsWith(".rsc")
  if (isRsc) path = path.slice(0, -4)
  if (!path.startsWith("/") || path.includes("\\") || path.includes("%") || path.split("/").some(p => p === "." || p === "..")) return null
  if (isRsc && !path.endsWith("/")) path += "/"
  return { path, isRsc }
}
