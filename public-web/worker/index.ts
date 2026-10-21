import renderer from "vinext/server/fetch-handler"
import { handleRequest } from "../lib/routing"
import { preflightReader, withGhostRequestScope } from "../lib/ghost"

export default {
  fetch(request: Request, env: Cloudflare.Env, ctx: ExecutionContext) {
    return withGhostRequestScope(() => handleRequest(request, env, async request => {
      const status = await preflightReader(request)
      const response = await renderer.fetch(request, env, ctx)
      return status === 404 && response.status === 200
        ? new Response(response.body, { status, headers: response.headers })
        : response
    }))
  },
}
