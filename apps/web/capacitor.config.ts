import type { CapacitorConfig } from "@capacitor/cli";

const config: CapacitorConfig = {
  appId: "com.lumen.agent",
  appName: "Lumen",
  webDir: "dist",
  android: {
    allowMixedContent: false,
    backgroundColor: "#07080b",
  },
  server: {
    androidScheme: "https",
  },
};

export default config;