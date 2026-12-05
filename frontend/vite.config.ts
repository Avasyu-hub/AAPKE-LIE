// vite.config.ts
import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import { VitePWA } from 'vite-plugin-pwa';

export default defineConfig({
  plugins: [
    react(),
    VitePWA({
      registerType: 'autoUpdate',
      includeAssets: ['favicon.ico', 'apple-touch-icon.png', 'hero.webp', 'hero.png', 'Mother_speaking_into_phone_81a00bd8.jpg'],
      manifest: {
        name: 'Aapke Liye — Disaster Relief Claim Assistant',
        short_name: 'Aapke Liye',
        description: 'AI-powered multilingual disaster relief claim assistance connecting victims and government.',
        theme_color: '#C0582F',
        background_color: '#F4EFE6',
        display: 'standalone',
        orientation: 'portrait',
        scope: '/',
        start_url: '/',
        icons: [
          {
            src: 'icon-192.png',
            sizes: '192x192',
            type: 'image/png',
          },
          {
            src: 'icon-512.png',
            sizes: '512x512',
            type: 'image/png',
          },
          {
            src: 'icon-512.png',
            sizes: '512x512',
            type: 'image/png',
            purpose: 'any maskable',
          },
        ],
      },
      workbox: {
        globPatterns: ['**/*.{js,css,html,ico,png,svg,webp,json,jpg}'],
        // sample test photos are not needed offline
        globIgnores: ['**/test_*.jpg'],
        navigateFallback: '/index.html',
        // Backend pages (DigiLocker consent, /api/docs, files) must reach the server, not the SPA shell.
        navigateFallbackDenylist: [/^\/api\//, /^\/storage\//, /^\/digilocker/, /^\/docs/, /^\/openapi\.json/, /^\/health/, /^\/audit\//, /^\/disasters\//, /^\/rules\//, /^\/schemes/, /^\/attest\//, /^\/staff\//, /^\/app\//, /^\/dl\//],
        runtimeCaching: [
          {
            urlPattern: ({ url }) => /^(\/api)?\/health/.test(url.pathname),
            handler: 'NetworkFirst',
            options: {
              cacheName: 'api-health',
              networkTimeoutSeconds: 3,
            },
          },
          {
            urlPattern: /^https:\/\/fonts\.googleapis\.com\/.*/i,
            handler: 'CacheFirst',
            options: {
              cacheName: 'google-fonts-cache',
              expiration: {
                maxEntries: 10,
                maxAgeSeconds: 60 * 60 * 24 * 365,
              },
              cacheableResponse: {
                statuses: [0, 200],
              },
            },
          },
          {
            urlPattern: /^https:\/\/fonts\.gstatic\.com\/.*/i,
            handler: 'CacheFirst',
            options: {
              cacheName: 'gstatic-fonts-cache',
              expiration: {
                maxEntries: 10,
                maxAgeSeconds: 60 * 60 * 24 * 365,
              },
              cacheableResponse: {
                statuses: [0, 200],
              },
            },
          },
        ],
      },
    }),
  ],
  server: {
    port: 5173,
    // Member 3's mesh helper (../../Member-3/offline-client/mesh.js) is imported directly.
    fs: { allow: ['.', '../../Member-3/offline-client'] },
  },
});
