import type { CapacitorConfig } from '@capacitor/cli';

const config: CapacitorConfig = {
  appId: 'com.lumen.agent',
  appName: 'Lumen',
  webDir: '../web',
  // Phase 0: load the local web build. Server URL is set at runtime
  // via localStorage 'lumen_api_base' (see apps/web/auth.js).
  // TODO (Phase 1): add PushNotifications + biometric lock plugins.
};

export default config;
