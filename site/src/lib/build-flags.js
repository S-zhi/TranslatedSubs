// 直接导出 Vite 的构建期常量，让暂停和自托管构建都移除试用客户端。
export const CLOUD_TRIAL_ENABLED = __CLOUD_TRIAL_ENABLED__;
export const CLOUD_TRIAL_PAUSED = __CLOUD_TRIAL_PAUSED__;
