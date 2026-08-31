import pkg from "../package.json";

/** 应用版本——与 package.json 同步（TopBar 展示，不再硬编码）。 */
export const APP_VERSION = `v${pkg.version}`;
