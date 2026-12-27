import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// 自托管构建不显示官网公告，也不加载试用客户端。
const cloudTrialEnabled = process.env.SUBTRANS_ENABLE_CLOUD_TRIAL !== '0';
// 免费云服务恢复后改为 false，重新构建即可恢复原有试用入口。
const freeCloudPaused = true;

export default defineConfig({
  plugins: [react()],
  base: './',
  define: {
    __CLOUD_TRIAL_ENABLED__: cloudTrialEnabled && !freeCloudPaused,
    __CLOUD_TRIAL_PAUSED__: cloudTrialEnabled && freeCloudPaused,
  },
  server: {
    host: '127.0.0.1',
    port: 5173,
    strictPort: true,
    proxy: {
      '/api/trials': {
        target: process.env.TRIAL_PROXY_TARGET || 'http://127.0.0.1:8001',
        changeOrigin: false,
      },
    },
  },
  preview: {
    host: '127.0.0.1',
    port: 4173,
    strictPort: true,
  },
});
