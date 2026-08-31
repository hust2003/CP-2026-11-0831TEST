/** maplibre 共享工具——pmtiles 协议注册 + match 表达式构造。
  业务地图（CityMap / MapCanvas）统一从这里取，避免两处复制。 */

import maplibregl from "maplibre-gl";
import { Protocol } from "pmtiles";

let registered = false;

/** 注册 pmtiles 协议（幂等）——所有 maplibre 地图共用本地瓦片源。 */
export function registerPmtilesProtocol(): void {
  if (registered) return;
  maplibregl.addProtocol("pmtiles", new Protocol().tile);
  registered = true;
}

/** Build a maplibre "match" expression mapping an MVT property to colors.
  注意：maplibre match 是严格类型比较——MVT 数字属性（如 building_type_idx）
  必须用数字字面量 key；纯数字字符串 key 在此自动转数字。 */
export function matchExpr(
  getKey: string,
  map: Record<string | number, string>,
  fallback: string,
): maplibregl.ExpressionSpecification {
  const args: (string | number | string[])[] = ["match", ["get", getKey]];
  for (const [k, v] of Object.entries(map)) {
    args.push(/^\d+$/.test(k) ? Number(k) : k, v);
  }
  args.push(fallback);
  return args as maplibregl.ExpressionSpecification;
}
