import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import tailwindcss from '@tailwindcss/vite';
import { readFileSync } from 'node:fs';

export default defineConfig({ base: '/monitoring/', plugins: [react(), tailwindcss(), {
  name: 'retain-upstream-notices',
  generateBundle() {
    this.emitFile({type: 'asset', fileName: 'LICENSES.md', source: readFileSync(new URL('./LICENSES.md', import.meta.url), 'utf8')});
  },
}] });
