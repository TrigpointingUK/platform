import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite';
import { resolve } from 'path';

// Polyfill plugin to fix webidl-conversions compatibility issue
const polyfillPlugin = () => ({
  name: 'polyfill-arraybuffer',
  configResolved() {
    // Apply polyfill before any modules load
    if (typeof ArrayBuffer !== 'undefined' && !Object.getOwnPropertyDescriptor(ArrayBuffer.prototype, 'resizable')) {
      Object.defineProperty(ArrayBuffer.prototype, 'resizable', {
        get: function() {
          return false;
        },
        configurable: true,
        enumerable: false,
      });
    }
    if (typeof SharedArrayBuffer !== 'undefined' && !Object.getOwnPropertyDescriptor(SharedArrayBuffer.prototype, 'growable')) {
      Object.defineProperty(SharedArrayBuffer.prototype, 'growable', {
        get: function() {
          return false;
        },
        configurable: true,
        enumerable: false,
      });
    }
  },
});

// https://vitejs.dev/config/
export default defineConfig({
  plugins: [
    polyfillPlugin(),
    react(),
    tailwindcss({
      configPath: './tailwind.config.js',
    }),
  ],
  // Base URL for the app:
  // - Development: '/'
  // - Staging: '/' (trigpointing.me root)
  // - Production: '/' (preview.trigpointing.uk root)
  // Set VITE_BASE_URL env var to override
  base: process.env.VITE_BASE_URL || '/',
  server: {
    headers: { 'Document-Policy': 'js-profiling' },
    port: 5173,
    strictPort: true,
  },
  preview: {
    headers: { 'Document-Policy': 'js-profiling' },
  },
  build: {
    outDir: 'dist',
    sourcemap: true,
  },
  test: {
    globals: true,
    environment: 'jsdom',
    setupFiles: ['./tests/polyfills.ts', './tests/setup.ts'],
    css: true, // Parse CSS imports
    // Reduce test output noise
    reporters: ['dot'],
    silent: true, // Suppress console.log output from tests
    // Use threads pool (more memory efficient than forks)
    pool: 'threads',
    // Increase timeouts to avoid worker termination issues
    testTimeout: 30000,
    hookTimeout: 30000,
    teardownTimeout: 10000,
    // Fix react-router ES module resolution issue
    server: {
      deps: {
        inline: ['react-router'],
      },
    },
    coverage: {
      provider: 'v8',
      reporter: ['text', 'json', 'html', 'lcov'],
      exclude: [
        'node_modules/',
        'tests/',
        '**/*.d.ts',
        '**/*.config.*',
        '**/dist/**',
      ],
      include: ['src/**/*.{ts,tsx}'],
    }
  }
})

