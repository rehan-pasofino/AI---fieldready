import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import { VitePWA } from 'vite-plugin-pwa'

// https://vite.dev/config/
export default defineConfig({
  server: {
    // Backend runs on :8000 in dev; cookies stay same-origin through the proxy
    proxy: {
      '/api': 'http://127.0.0.1:8000',
    },
  },
  preview: {
    proxy: {
      '/api': 'http://127.0.0.1:8000',
    },
  },
  plugins: [
    vue(),
    VitePWA({
      registerType: 'prompt',
      includeAssets: ['fonts/*', 'brand/logos/*.svg', 'brand/graphics/*.svg'],
      workbox: {
        // Never serve the SPA shell for backend routes (OAuth redirects, API)
        navigateFallbackDenylist: [/^\/api\//],
        // Read endpoints: serve from network, fall back to cache when offline
        runtimeCaching: [
          {
            urlPattern: ({ url }) =>
              url.pathname.startsWith('/api/meetings') ||
              url.pathname.startsWith('/api/org/members') ||
              url.pathname.startsWith('/api/notifications'),
            handler: 'NetworkFirst',
            options: {
              cacheName: 'fieldready-api-reads',
              networkTimeoutSeconds: 5,
              expiration: { maxEntries: 60, maxAgeSeconds: 60 * 60 * 24 },
              cacheableResponse: { statuses: [0, 200] },
            },
          },
        ],
      },
      // White-label: the manifest is served per-host by the backend
      // (/api/public/pwa/manifest.webmanifest — org name + generated icons),
      // linked manually in index.html. The plugin only builds the SW.
      manifest: false,
    }),
  ],
})
