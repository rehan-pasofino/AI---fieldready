/// <reference types="vite/client" />
/// <reference types="vite-plugin-pwa/vue" />
/// <reference types="vite-plugin-pwa/info" />

interface ImportMetaEnv {
  /**
   * Canonical app origin all OAuth logins route through
   * (e.g. https://app.aicgbuilds.com). Unset in dev → the current origin.
   */
  readonly VITE_APP_ORIGIN?: string
}
