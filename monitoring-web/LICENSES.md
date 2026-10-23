# Selective upstream reuse

## Shadcn Dashboard

The dashboard shell in `src/layout.tsx`, theme tokens and selected Lyra rules in
`src/dashboard.css`, and vendored primitives in `src/components/ui/` (plus
`src/hooks/use-mobile.ts` and `src/lib/utils.ts`) are adapted from
https://github.com/shadcndashboard/shadcndashboard at
`386235c3199168fa743db593d7acf014a40f1ca1`:

- `src/layouts/full/FullLayout.tsx` and `src/layouts/full/vertical/sidebar/Sidebar.tsx`
- `src/css/globals.css` and `src/css/styles/style-lyra.css`
- `src/components/ui/{badge,button,card,input,separator,sheet,sidebar,skeleton,table,tooltip}.tsx`
- `src/hooks/use-mobile.ts` and `src/lib/utils.ts`

Local adaptations retain system fonts and the light monitoring theme, remove
sidebar cookie writes, expose toggle expansion state, use relative imports,
and leave table scrolling to the existing named keyboard-accessible region.
Table cells wrap and headers default to column scope. Monitoring routes,
read-only data, filters, freshness and telemetry retain their application owners.

### Shadcn Dashboard — upstream LICENSE (verbatim)

MIT License

Copyright (c) 2026 Shadcn Dashboard

Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated documentation files (the "Software"), to deal in the Software without restriction, including without limitation the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to permit persons to whom the Software is furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.

## Earlier implementation provenance

The prior semantic table family in `src/ui.tsx` and relative React Router route
composition were adapted from the free `vite-version` sources of
https://github.com/shadcnstore/shadcn-dashboard-landing-template at
`866423741fa4b62d5e9427603cb2174aedf00f80`:
`src/components/ui/table.tsx`, `src/config/routes.tsx`.
These notices are retained for the earlier adaptations.

The prior button was a minimal adaptation of the shadcn Base UI variant at
https://github.com/shadcn-ui/ui/blob/main/apps/v4/registry/bases/base/ui/button.tsx
(retrieved 2026-10-22), with one style rather than unused variant machinery.
The replacement dashboard primitives also derive from shadcn/ui.

## ShadcnStore — upstream License.md (verbatim)

MIT License

Copyright (c) 2025 ShadcnStore

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.

## shadcn/ui — upstream LICENSE.md (verbatim)

MIT License

Copyright (c) 2023 shadcn

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
