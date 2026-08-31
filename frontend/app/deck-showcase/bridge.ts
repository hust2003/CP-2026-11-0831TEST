/**
 * deck-showcase 专用 pmtiles fetch 桥 —— 零项目模块 import（不碰 @/lib、store），
 * 独立于主应用的 maplibre 渲染（此处为 deck.gl 的 MVTLayer 提供瓦片）。
 * 仅 Chrome 可看（deck.gl 9 的 shader 在本项目其余浏览器渲染失败）。
 */
import { PMTiles } from "pmtiles";

const PMTILES_URL = "/data/city/%E8%A5%BF%E5%AE%89/%E8%A5%BF%E5%AE%89.pmtiles";

let cached: ((url: string) => Promise<Response>) | null = null;

/** 返回 (url) => Response 桥：把 "{z}/{x}/{y}" 映射到本地 pmtiles 归档。 */
export function createPmtilesFetch(): (url: string) => Promise<Response> {
  if (cached) return cached;
  const pmtiles = new PMTiles(PMTILES_URL);
  cached = async (url: string): Promise<Response> => {
    const match = url.match(/^(\d+)\/(\d+)\/(\d+)$/);
    if (!match) throw new Error(`Unexpected tile URL: ${url}`);
    const z = parseInt(match[1]!, 10);
    const x = parseInt(match[2]!, 10);
    const y = parseInt(match[3]!, 10);
    const range = await pmtiles.getZxy(z, x, y);
    // 缺失瓦片必须返回空响应（deck.gl 渲染循环）
    if (!range) {
      return new Response(new ArrayBuffer(0), {
        headers: { "Content-Type": "application/vnd.mapbox-vector-tile" },
      });
    }
    return new Response(range.data, {
      headers: { "Content-Type": "application/vnd.mapbox-vector-tile" },
    });
  };
  return cached;
}
