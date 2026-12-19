import { defineConfig } from 'cf/config';

export default defineConfig({
  worker: {
    name: 'z0-os-setup',
    compatibilityDate: '2026-12-19',
    domains: ['setup.z0.quest'],
  },
});
